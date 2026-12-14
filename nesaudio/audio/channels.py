"""
NES audio channel implementations.

Each channel produces a per-sample *DAC level* (pulse/triangle/noise in the
0..15 range, DMC in 0..127) rather than a normalized [-1, 1] waveform.  The
mixer then combines those levels with the console's non-linear formula.  Every
channel runs its output through a short attack/release envelope so that notes
fade in and out over a couple of milliseconds instead of hard-switching, which
removes the clicks the old on/off gate produced.
"""

from typing import Dict, Optional

import numpy as np
from numpy.typing import NDArray

from . import apu
from .waveforms import (
    generate_noise_block,
    generate_pulse_block,
    generate_triangle_block,
)
from ..config import NES_PULSE_DUTY_CYCLES, SAMPLE_RATE
from ..music.instruments import Instrument

# Sub-block size when modulation (sweep, slide, or vibrato) is active.
_MOD_STEP_SAMPLES = 64


class Envelope:
    """Linear attack/sustain/release gain used to de-click note transitions."""

    def __init__(self, sample_rate: int, attack: float = 0.0020,
                 release: float = 0.0060):
        self.attack_samples = max(1, int(attack * sample_rate))
        self.release_samples = max(1, int(release * sample_rate))
        self.gain = 0.0
        self.gate = False
        self.finished = True
        self.instant = False

    def note_on(self):
        self.gate = True
        self.finished = False

    def note_off(self):
        self.gate = False

    def reset(self):
        self.gain = 0.0
        self.gate = False
        self.finished = True

    def process(self, num_samples: int) -> np.ndarray:
        """Return a length-``num_samples`` gain ramp and advance internal state."""
        if num_samples <= 0:
            return np.zeros(0, dtype=np.float32)
        if self.instant:
            self.finished = not self.gate
            self.gain = float(self.gate)
            return np.full(num_samples, self.gain, dtype=np.float32)

        step = (1.0 / self.attack_samples) if self.gate else (-1.0 / self.release_samples)
        ramp = self.gain + step * np.arange(1, num_samples + 1, dtype=np.float32)
        np.clip(ramp, 0.0, 1.0, out=ramp)

        self.gain = float(ramp[-1])
        if not self.gate and self.gain <= 0.0:
            self.finished = True
        return ramp

    def timed(self, frames: int, remaining: int) -> tuple[np.ndarray, int]:
        """The last active sample belongs to the note, even at a block edge."""
        if remaining < 0 or remaining > frames:
            return self.process(frames), remaining - frames if remaining >= 0 else -1
        gain = np.empty(frames, dtype=np.float32)
        gain[:remaining] = self.process(remaining)
        self.note_off()
        if remaining < frames:
            gain[remaining:] = self.process(frames - remaining)
        return gain, -1


class VolumeDecayEnvelope:
    """Hardware-style 4-bit stepped volume decay envelope (NES $4000/$400C).

    When inactive (``enabled=False``), channels output their constant 4-bit
    volume level. When enabled via ``configure(decay_seconds, loop)`` or
    ``configure_rate(rate_period, loop)``, the DAC level steps downward through
    discrete 4-bit integer steps until reaching 0 (or wrapping if ``loop``).
    """

    def __init__(self, sample_rate: int, region: str = "ntsc"):
        self.sample_rate = sample_rate
        self.region = region
        self.enabled = False
        self.loop = False
        self.samples_per_step = 1.0
        self._accumulator = 0.0
        self._decay_level = apu.MAX_VOLUME

    def disable(self):
        self.enabled = False
        self._accumulator = 0.0
        self._decay_level = apu.MAX_VOLUME

    def configure_seconds(self, decay_seconds: Optional[float], loop: bool = False):
        """Decay from current level to 0 over approximately ``decay_seconds``."""
        if decay_seconds is None or decay_seconds <= 0.0:
            self.disable()
            return
        self.enabled = True
        self.loop = loop
        self.samples_per_step = max(1.0, (decay_seconds * self.sample_rate) / apu.MAX_VOLUME)
        self._accumulator = 0.0
        self._decay_level = apu.MAX_VOLUME

    def configure_rate(self, divider_period: int, loop: bool = False):
        """Authentic 2A03 divider period (0..15) clocked at 240 Hz (NTSC) / 200 Hz (PAL)."""
        period = int(np.clip(divider_period, 0, 15))
        frame_hz = apu.region_frame_rate(self.region)
        self.enabled = True
        self.loop = loop
        self.samples_per_step = max(1.0, (period + 1) * (self.sample_rate / frame_hz))
        self._accumulator = 0.0
        self._decay_level = apu.MAX_VOLUME

    def restart(self, start_level: int = apu.MAX_VOLUME):
        self._accumulator = 0.0
        self._decay_level = int(np.clip(start_level, 0, apu.MAX_VOLUME))

    def process(self, num_samples: int, max_level: int) -> np.ndarray:
        """Return per-sample 4-bit DAC level array scaled by ``max_level``."""
        if num_samples <= 0:
            return np.zeros(0, dtype=np.float32)
        if not self.enabled:
            return np.full(num_samples, float(max_level), dtype=np.float32)

        step_positions = self._accumulator + np.arange(num_samples, dtype=np.float64)
        steps_elapsed = np.floor(step_positions / self.samples_per_step).astype(np.int64)

        total_elapsed = int(np.floor((self._accumulator + num_samples) / self.samples_per_step))
        self._accumulator = (self._accumulator + num_samples) - total_elapsed * self.samples_per_step

        if self.loop:
            levels = (self._decay_level - steps_elapsed) % (apu.MAX_VOLUME + 1)
            self._decay_level = int((self._decay_level - total_elapsed) % (apu.MAX_VOLUME + 1))
        else:
            levels = np.maximum(0, self._decay_level - steps_elapsed)
            self._decay_level = int(max(0, self._decay_level - total_elapsed))

        # Scale stepped decay [0..15] by channel's configured max_level [0..15].
        scaled = np.round(levels * (max_level / float(apu.MAX_VOLUME)))
        return scaled.astype(np.float32)


class SweepUnit:
    """Authentic NES 2A03 Pulse Sweep Unit (clocked at 120 Hz NTSC / 100 Hz PAL)."""

    def __init__(self, sample_rate: int, channel_id: int = 1, region: str = "ntsc"):
        self.sample_rate = sample_rate
        self.channel_id = channel_id
        self.region = region
        self.enabled = False
        self.period = 0  # 0..7 (half-frames between updates)
        self.negate = False  # True -> pitch rises (timer decreases)
        self.shift = 0  # 0..7
        self._samples_per_half_frame = sample_rate / (apu.region_frame_rate(region) * 0.5)
        self._accumulator = 0.0
        self._divider = 0

    def configure(self, enabled: bool = False, period: int = 0,
                  negate: bool = False, shift: int = 0):
        self.enabled = bool(enabled)
        self.period = int(np.clip(period, 0, 7))
        self.negate = bool(negate)
        self.shift = int(np.clip(shift, 0, 7))
        self._accumulator = 0.0
        self._divider = self.period

    def reset(self):
        self.enabled = False
        self._accumulator = 0.0
        self._divider = 0

    def target_timer(self, current_timer: int) -> int:
        change = current_timer >> self.shift
        if self.negate:
            # Hardware quirk: Pulse 1 uses one's complement (-change - 1),
            # Pulse 2 uses two's complement (-change).
            return current_timer - change - (1 if self.channel_id == 1 else 0)
        return current_timer + change

    def is_muting(self, current_timer: int) -> bool:
        if current_timer < apu.PULSE_MIN_TIMER:
            return True
        if not self.negate and self.target_timer(current_timer) > apu.TIMER_MAX:
            return True
        return False

    def advance(self, num_samples: int, current_timer: int) -> tuple[int, bool]:
        """Advance sweep by ``num_samples``, returning ``(new_timer, muted)``."""
        if not self.enabled or self.shift == 0:
            return current_timer, current_timer < apu.PULSE_MIN_TIMER

        self._accumulator += num_samples
        timer = current_timer
        while self._accumulator >= self._samples_per_half_frame:
            self._accumulator -= self._samples_per_half_frame
            if self._divider == 0:
                if not self.is_muting(timer):
                    nxt = self.target_timer(timer)
                    if nxt >= 0:
                        timer = nxt
                self._divider = self.period
            else:
                self._divider -= 1

        return timer, self.is_muting(timer)


class BaseChannel:
    """Base class for all NES audio channels."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, region: str = "ntsc"):
        self.sample_rate = sample_rate
        self.region = region.lower()
        self.cpu_clock = apu.region_clock(self.region)
        self.volume = 0.8
        self.enabled = True
        self.frequency = 0.0
        self.duty_cycle = 0.5
        self._env = Envelope(sample_rate)
        self._decay = VolumeDecayEnvelope(sample_rate, self.region)
        self.strict = False

    def set_region(self, region: str):
        self.region = region.lower()
        self.cpu_clock = apu.region_clock(self.region)
        self._decay.region = self.region

    @property
    def level(self) -> int:
        """Current 4-bit (0..15) DAC level for this channel's volume."""
        return apu.volume_to_level(self.volume)

    @property
    def active(self) -> bool:
        """True while the channel is enabled and producing sound."""
        return self.enabled and not self._env.finished

    def set_volume(self, volume: float):
        self.volume = float(np.clip(volume, 0.0, 1.0))

    def set_enabled(self, enabled: bool):
        self.enabled = bool(enabled)
        if not self.enabled:
            self._env.reset()

    def set_decay(self, decay_seconds: Optional[float], loop: bool = False):
        """Enable or disable hardware-style stepped volume decay."""
        if self.strict and decay_seconds and decay_seconds > 0:
            ticks = decay_seconds * apu.region_frame_rate(self.region) / apu.MAX_VOLUME
            self._decay.configure_rate(round(ticks) - 1, loop=loop)
        else:
            self._decay.configure_seconds(decay_seconds, loop=loop)

    def set_decay_rate(self, divider_period: int, loop: bool = False):
        """Enable authentic 2A03 envelope divider decay (period 0..15)."""
        self._decay.configure_rate(divider_period, loop=loop)

    def note_off(self):
        self._env.note_off()

    def generate(self, num_samples: int) -> np.ndarray:
        return np.zeros(num_samples, dtype=np.float32)


class _PitchedChannel(BaseChannel):
    """Shared pitch slide and vibrato helpers for Pulse and Triangle channels."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, region: str = "ntsc"):
        super().__init__(sample_rate, region)
        self.phase = 0.0
        self._base_frequency = 0.0
        self._slide_start_freq = 0.0
        self._slide_target_freq = 0.0
        self._slide_total_samples = 0
        self._slide_elapsed = 0
        self._vibrato_depth = 0.0  # semitones
        self._vibrato_rate = 0.0  # Hz
        self._vibrato_phase = 0.0  # cycles
        self._vibrato_delay = 0
        self._instrument: Optional[Instrument] = None
        self._instrument_pos = 0
        self._macro_level = 15

    def clear_modulation(self):
        self._slide_target_freq = 0.0
        self._slide_total_samples = 0
        self._slide_elapsed = 0
        self._vibrato_depth = 0.0
        self._vibrato_rate = 0.0
        self._vibrato_phase = 0.0
        self._vibrato_delay = 0
        self.set_instrument(None)

    def set_instrument(self, instrument: Optional[Instrument]):
        self._instrument = instrument
        self._instrument_pos = 0
        self._macro_level = 15
        if instrument:
            self.set_decay(instrument.decay)
            self.set_vibrato(
                instrument.vibrato_depth, instrument.vibrato_rate, instrument.vibrato_delay
            )

    @property
    def level(self) -> int:
        return apu.volume_to_level(self.volume * self._macro_level / 15)

    def generate(self, num_samples: int) -> np.ndarray:
        patch = self._instrument
        if not self.active or (patch is None and not self._vibrato_delay) or num_samples <= 0:
            return self._synthesize(num_samples)
        result = np.empty(num_samples, dtype=np.float32)
        cursor = 0
        frame = self.sample_rate * 4 / apu.region_frame_rate(self.region)
        while cursor < num_samples:
            count = num_samples - cursor
            if patch:
                tick = int((self._instrument_pos + 0.5) / frame)
                if patch.duty:
                    self.duty_cycle = patch.duty[min(tick, len(patch.duty) - 1)]
                if patch.envelope:
                    self._macro_level = patch.envelope[min(tick, len(patch.envelope) - 1)]
                if tick + 1 < max(len(patch.duty), len(patch.envelope)):
                    count = min(count, max(1, round((tick + 1) * frame) - self._instrument_pos))
            if self._vibrato_delay:
                count = min(count, self._vibrato_delay)
            result[cursor:cursor + count] = self._synthesize(count)
            self._vibrato_delay = max(0, self._vibrato_delay - count)
            self._instrument_pos += count
            cursor += count
        return result

    def _synthesize(self, num_samples: int) -> np.ndarray:
        raise NotImplementedError

    def set_pitch_slide(self, target_frequency: float, duration_seconds: float):
        if target_frequency > 0.0 and duration_seconds > 0.0 and self._base_frequency > 0.0:
            self._slide_start_freq = self._base_frequency
            self._slide_target_freq = float(target_frequency)
            self._slide_total_samples = max(1, int(round(duration_seconds * self.sample_rate)))
            self._slide_elapsed = 0
        else:
            self._slide_target_freq = 0.0
            self._slide_total_samples = 0
            self._slide_elapsed = 0

    def set_vibrato(self, depth_semitones: float = 0.0, rate_hz: float = 0.0,
                    delay: float = 0.0):
        self._vibrato_depth = max(0.0, float(depth_semitones))
        self._vibrato_rate = max(0.0, float(rate_hz))
        self._vibrato_phase = 0.0
        self._vibrato_delay = round(delay * self.sample_rate)

    def _has_pitch_modulation(self) -> bool:
        return (
            (self._slide_target_freq > 0.0 and self._slide_total_samples > 0)
            or (not self._vibrato_delay and self._vibrato_depth > 0.0 and self._vibrato_rate > 0.0)
        )

    def _next_modulated_frequency(self, step_samples: int) -> float:
        freq = self._base_frequency
        if self._slide_target_freq > 0.0 and self._slide_total_samples > 0:
            frac = min(1.0, self._slide_elapsed / self._slide_total_samples)
            # Log-frequency interpolation produces a constant-rate musical pitch glide.
            freq = self._slide_start_freq * ((self._slide_target_freq / self._slide_start_freq) ** frac)
            self._slide_elapsed = min(self._slide_total_samples, self._slide_elapsed + step_samples)

        if not self._vibrato_delay and self._vibrato_depth > 0 and self._vibrato_rate > 0 and freq > 0:
            semitone_offset = self._vibrato_depth * np.sin(2.0 * np.pi * self._vibrato_phase)
            freq *= float(2.0 ** (semitone_offset / 12.0))
            self._vibrato_phase = (
                self._vibrato_phase + (self._vibrato_rate * step_samples / self.sample_rate)
            ) % 1.0

        return freq


class PulseChannel(_PitchedChannel):
    """NES Pulse Wave Channel (two available on the NES)."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, channel_id: int = 1,
                 region: str = "ntsc"):
        super().__init__(sample_rate, region)
        self.channel_id = channel_id
        self.duty_cycle = 0.5
        self.sweep = SweepUnit(sample_rate, channel_id=channel_id, region=region)
        self._timer = apu.TIMER_MAX

    def set_region(self, region: str):
        super().set_region(region)
        self.sweep.region = self.region
        self.sweep._samples_per_half_frame = self.sample_rate / (
            apu.region_frame_rate(self.region) * 0.5
        )

    def set_frequency(self, frequency: float):
        """Set frequency in Hz, snapped to the nearest NES pulse timer period."""
        if self.strict:
            # A timer-high write restarts the NES eight-step duty sequencer.
            self.phase = 5 / 8 if self.duty_cycle == 0.75 else 7 / 8
        self.frequency = apu.quantize_pulse_frequency(frequency, self.cpu_clock)
        self._base_frequency = self.frequency
        self._timer = apu.pulse_timer(frequency, self.cpu_clock) if frequency > 0 else apu.TIMER_MAX
        self._decay.restart()
        self._env.note_on()

    def set_duty_cycle(self, duty_cycle: float):
        """Snap to the closest NES duty cycle (0.125, 0.25, 0.5, 0.75)."""
        self.duty_cycle = min(NES_PULSE_DUTY_CYCLES, key=lambda x: abs(x - duty_cycle))

    def configure_sweep(self, enabled: bool = False, period: int = 0,
                        negate: bool = False, shift: int = 0):
        """Configure the hardware pulse sweep unit."""
        self.sweep.configure(enabled=enabled, period=period, negate=negate, shift=shift)

    def _synthesize(self, num_samples: int) -> np.ndarray:
        if not self.enabled or self._env.finished or num_samples <= 0:
            return np.zeros(max(0, num_samples), dtype=np.float32)

        gain = self._env.process(num_samples)
        levels = self._decay.process(num_samples, self.level)

        if self.frequency <= 0 and not self.sweep.enabled:
            return np.zeros(num_samples, dtype=np.float32)

        if not self.sweep.enabled and not self._has_pitch_modulation():
            shape, self.phase = generate_pulse_block(
                num_samples, self.frequency, self.sample_rate, self.duty_cycle, self.phase
            )
            return shape * levels * gain

        # Sub-block synthesis when sweep, slide, or vibrato is modulating pitch.
        shape = np.zeros(num_samples, dtype=np.float32)
        pos = 0
        while pos < num_samples:
            step = min(_MOD_STEP_SAMPLES, num_samples - pos)
            if self.sweep.enabled:
                self._timer, muted = self.sweep.advance(step, self._timer)
                if muted:
                    self.frequency = 0.0
                    pos += step
                    continue
                self.frequency = self.cpu_clock / (apu.PULSE_TIMER_DIVIDER * (self._timer + 1))
            else:
                mod_freq = self._next_modulated_frequency(step)
                self.frequency = apu.quantize_pulse_frequency(mod_freq, self.cpu_clock)

            if self.frequency > 0:
                seg, self.phase = generate_pulse_block(
                    step, self.frequency, self.sample_rate, self.duty_cycle, self.phase
                )
                shape[pos:pos + step] = seg
            pos += step

        return shape * levels * gain


class TriangleChannel(_PitchedChannel):
    """NES Triangle Wave Channel (one available on the NES)."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, region: str = "ntsc",
                 authentic_volume: bool = False):
        super().__init__(sample_rate, region)
        self.authentic_volume = authentic_volume

    def set_frequency(self, frequency: float):
        """Set frequency in Hz, snapped to the nearest NES triangle timer period."""
        self.frequency = apu.quantize_triangle_frequency(frequency, self.cpu_clock)
        self._base_frequency = self.frequency
        self._env.note_on()

    def _synthesize(self, num_samples: int) -> np.ndarray:
        if not self.enabled or self._env.finished or num_samples <= 0:
            return np.zeros(max(0, num_samples), dtype=np.float32)

        gain = self._env.process(num_samples)
        if self.frequency <= 0:
            return np.zeros(num_samples, dtype=np.float32)

        dac_level = float(apu.MAX_VOLUME) if self.authentic_volume else float(self.level)

        if not self._has_pitch_modulation():
            shape, self.phase = generate_triangle_block(
                num_samples, self.frequency, self.sample_rate, self.phase
            )
            return (shape * dac_level) * gain

        shape = np.zeros(num_samples, dtype=np.float32)
        pos = 0
        while pos < num_samples:
            step = min(_MOD_STEP_SAMPLES, num_samples - pos)
            mod_freq = self._next_modulated_frequency(step)
            self.frequency = apu.quantize_triangle_frequency(mod_freq, self.cpu_clock)
            if self.frequency > 0:
                seg, self.phase = generate_triangle_block(
                    step, self.frequency, self.sample_rate, self.phase
                )
                shape[pos:pos + step] = seg
            pos += step

        return (shape * dac_level) * gain


class NoiseChannel(BaseChannel):
    """NES Noise Channel (one available on the NES)."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, region: str = "ntsc"):
        super().__init__(sample_rate, region)
        self.period = 8  # 0-15
        self.mode = "random"  # "random" or "periodic"
        self.lfsr_state = 1
        self.accumulator = 0.0
        self.length_remaining = -1  # samples; <0 means "until note_off"

    def set_period(self, period: int):
        self.period = int(np.clip(period, 0, 15))

    def set_mode(self, mode: str):
        if mode in ("random", "periodic"):
            self.mode = mode

    def trigger(self, duration: Optional[float] = None):
        """Start the noise. With ``duration`` it auto-stops on the exact sample."""
        self._decay.restart()
        self._env.note_on()
        if duration is None:
            self.length_remaining = -1
        else:
            self.length_remaining = max(0, int(round(duration * self.sample_rate)))

    def note_off(self):
        super().note_off()
        self.length_remaining = -1

    def generate(self, num_samples: int) -> np.ndarray:
        if not self.enabled or self._env.finished or num_samples <= 0:
            return np.zeros(max(0, num_samples), dtype=np.float32)

        gain, self.length_remaining = self._env.timed(num_samples, self.length_remaining)

        levels = self._decay.process(num_samples, self.level)
        shape, self.lfsr_state, self.accumulator = generate_noise_block(
            num_samples,
            self.sample_rate,
            self.period,
            self.mode,
            self.lfsr_state,
            self.accumulator,
            cpu_clock=self.cpu_clock,
            period_table=apu.noise_period_table(self.region),
        )
        return shape * levels * gain


class DMCChannel(BaseChannel):
    """NES DMC (Delta Modulation Channel) with sample bank & 1-bit DPCM support."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, region: str = "ntsc"):
        super().__init__(sample_rate, region)
        self.sample_bank: Dict[str, np.ndarray] = {}
        self.sample_data: Optional[np.ndarray] = None
        self.current_sample_id: Optional[str] = None
        self.position = 0
        self.loop = False
        self.length_remaining = -1

    def load_sample(self, data: np.ndarray, loop: bool = False,
                    sample_id: str = "default"):
        """Load a PCM sample array (in [-1, 1]) into the sample bank."""
        arr = np.asarray(data, dtype=np.float32)
        self.sample_bank[sample_id] = arr
        self.sample_data = arr
        self.current_sample_id = sample_id
        self.loop = loop
        self.position = 0

    def load_dpcm(self, dpcm_bytes: bytes, sample_id: str = "default",
                  rate_index: int = 15, initial_level: int = 64,
                  loop: bool = False):
        """Decode NES 1-bit DPCM bytes and store them under ``sample_id``."""
        pcm = apu.decode_dpcm(
            dpcm_bytes,
            initial_level=initial_level,
            rate_index=rate_index,
            sample_rate=self.sample_rate,
            region=self.region,
        )
        self.load_sample(pcm, loop=loop, sample_id=sample_id)

    def clear_samples(self):
        self.sample_bank.clear()
        self.sample_data = None
        self.current_sample_id = None
        self.position = 0

    def trigger(self, sample_id: Optional[str] = None,
                duration: Optional[float] = None):
        """Trigger playback of ``sample_id`` (or the currently loaded sample)."""
        if sample_id is not None:
            if sample_id not in self.sample_bank:
                return
            self.sample_data = self.sample_bank[sample_id]
            self.current_sample_id = sample_id
        if self.sample_data is not None and len(self.sample_data) > 0:
            self.position = 0
            self._env.note_on()
            if duration is None:
                self.length_remaining = -1
            else:
                self.length_remaining = max(0, int(round(duration * self.sample_rate)))

    def note_off(self):
        super().note_off()
        self.length_remaining = -1

    def generate(self, num_samples: int) -> np.ndarray:
        if (
            not self.enabled
            or self._env.finished
            or self.sample_data is None
            or len(self.sample_data) == 0
            or num_samples <= 0
        ):
            return np.zeros(max(0, num_samples), dtype=np.float32)

        sample_len = len(self.sample_data)
        remaining = self.length_remaining
        if not self.loop:
            available = sample_len - self.position
            remaining = available if remaining < 0 else min(remaining, available)
        count = num_samples if remaining < 0 else min(remaining, num_samples)
        if not self._env.gate:
            count = 0
        raw: NDArray[np.float32] = np.empty(num_samples, dtype=np.float32)
        if self.loop:
            raw[:count] = self.sample_data[(self.position + np.arange(count)) % sample_len]
            self.position = (self.position + count) % sample_len
        else:
            raw[:count] = self.sample_data[self.position:self.position + count]
            self.position += count
        # Hold the last DAC value through release instead of reading the next hit.
        raw[count:] = self.sample_data[self.position - 1]
        gain, self.length_remaining = self._env.timed(num_samples, remaining)
        return np.clip((raw + 1.0) * 0.5, 0.0, 1.0) * (127.0 * self.volume) * gain


class ChannelManager:
    """Manages all NES audio channels."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, region: str = "ntsc",
                 authentic_triangle: bool = False):
        self.sample_rate = sample_rate
        self.region = region.lower()
        self.pulse1 = PulseChannel(sample_rate, channel_id=1, region=self.region)
        self.pulse2 = PulseChannel(sample_rate, channel_id=2, region=self.region)
        self.triangle = TriangleChannel(
            sample_rate, region=self.region, authentic_volume=authentic_triangle
        )
        self.noise = NoiseChannel(sample_rate, region=self.region)
        self.dmc = DMCChannel(sample_rate, region=self.region)

        self.channels = [self.pulse1, self.pulse2, self.triangle, self.noise, self.dmc]

    def set_region(self, region: str):
        self.region = region.lower()
        for channel in self.channels:
            channel.set_region(self.region)

    def set_strict(self, enabled: bool) -> None:
        for channel in self.channels:
            channel.strict = enabled
            channel._env.instant = enabled

    def get_channel(self, name: str) -> Optional[BaseChannel]:
        channel_map = {
            "pulse1": self.pulse1,
            "pulse2": self.pulse2,
            "triangle": self.triangle,
            "noise": self.noise,
            "dmc": self.dmc,
        }
        return channel_map.get(name.lower())

    def reset_all(self, preserve: Optional[str] = None, *, only: Optional[str] = None):
        """A live performer keeps ownership across seeks and loop boundaries."""
        keep = self.get_channel(preserve) if preserve else None
        target = self.get_channel(only) if only else None
        for channel in self.channels:
            if channel is keep or (target and channel is not target):
                continue
            channel._env.reset()
            channel._decay.disable()
            if hasattr(channel, "phase"):
                channel.phase = 0.0
            if hasattr(channel, "clear_modulation"):
                channel.clear_modulation()
            if hasattr(channel, "sweep"):
                channel.sweep.reset()
        if self.noise is not keep and (not target or self.noise is target):
            self.noise.lfsr_state = 1
            self.noise.accumulator = 0.0
            self.noise.length_remaining = -1
        if self.dmc is not keep and (not target or self.dmc is target):
            self.dmc.position = 0
            self.dmc.length_remaining = -1
