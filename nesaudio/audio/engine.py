"""
Main audio engine with sounddevice integration
"""

import logging
import math
import threading
from typing import TYPE_CHECKING, Dict, List, Optional

import numpy as np

from ..config import BUFFER_SIZE, SAMPLE_RATE
from ..music.instruments import Instrument
from ..music.native import NativeTrack
from ..music.parser import SampleDefinition, Song
from .apu import decode_dpcm
from .channels import ChannelManager, PulseChannel, TriangleChannel
from .drums import drum_bank
from .mixer import PROFILES, Mixer
from .recorder import Recorder
from .scheduler import EventScheduler, SFXScheduler, SFXStep
from .spectrum import SpectrumAnalyzer

if TYPE_CHECKING:
    from sounddevice import OutputStream


logger = logging.getLogger(__name__)

_CHANNEL_NAMES = ["pulse1", "pulse2", "triangle", "noise", "dmc"]


class AudioEngine:
    """Main audio engine coordinating all audio components."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, buffer_size: int = BUFFER_SIZE,
                 region: str = "ntsc", authentic_triangle: bool = False):
        if sample_rate <= 0 or buffer_size <= 0:
            raise ValueError("Sample rate and block size must be positive")
        self.sample_rate = sample_rate
        self.buffer_size = buffer_size

        # Audio components
        self.channels = ChannelManager(
            sample_rate, region=region, authentic_triangle=authentic_triangle
        )
        self.mixer = Mixer(master_volume=0.7, sample_rate=sample_rate)
        self.spectrum = SpectrumAnalyzer(sample_rate)
        self.recorder = Recorder(sample_rate)
        self._song: Song | None = None
        self._native: NativeTrack | None = None
        self._practice: tuple[float, float] | None = None
        self._pending_seek: float | None = None
        self._takeover: str | None = None
        self._live_instrument: Instrument | None = None
        self._triangle_preference = authentic_triangle
        self.channels.dmc.sample_bank.update(drum_bank(sample_rate, region))

        # Sample-accurate song playback & SFX (driven from the audio callback).
        self.scheduler = EventScheduler(sample_rate)
        self.sfx_scheduler = SFXScheduler(sample_rate)
        self.sample_position = 0
        self._live_sample_clock = 0
        self.paused = False

        # Oscilloscope ring buffer & per-channel VU peak meters.
        self._wave_buf = np.zeros(2048, dtype=np.float32)
        self._traces = {name: np.zeros(256, dtype=np.float32) for name in _CHANNEL_NAMES}
        self._channel_levels: Dict[str, float] = {name: 0.0 for name in _CHANNEL_NAMES}

        # Solo state tracking.
        self._solo_channel: Optional[str] = None
        self._pre_solo_enabled: Dict[str, bool] = {}

        # Authentic 60 Hz chiptune arpeggiator state (evaluated in audio callback).
        self._arp_channel: str = "pulse1"
        self._arp_frequencies: List[float] = []
        self._arp_index: int = 0
        self._arp_accum: float = 0.0
        self._arp_step_samples: float = sample_rate / 60.0

        # Audio stream
        self.stream: Optional[OutputStream] = None
        self.is_running = False

        # Thread safety
        self.lock = threading.RLock()

    def start(self):
        """Start the audio engine."""
        if self.is_running:
            return

        try:
            # Importing sounddevice initializes PortAudio; offline paths do not need it.
            import sounddevice as sd

            try:
                sd.check_output_settings(samplerate=self.sample_rate, channels=2, dtype="float32")
                outputs = 2
            except sd.PortAudioError:
                outputs = 1
            self.stream = sd.OutputStream(
                samplerate=self.sample_rate,
                blocksize=self.buffer_size,
                channels=outputs,
                dtype=np.float32,
                callback=self._audio_callback,
            )
            self.stream.start()
            self.is_running = True
        except Exception as e:
            logger.error("Error starting audio engine: %s", e)
            raise

    def stop(self):
        """Stop the audio engine."""
        if not self.is_running:
            return

        self.is_running = False

        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None

        # Stop recording if active (save off-lock after stream stops).
        if self.recorder.is_recording:
            self.stop_recording()

    def _audio_callback(self, outdata: np.ndarray, frames: int, time_info, status):
        """Audio callback function called by sounddevice in the audio thread."""
        if status:
            logger.warning("Audio callback status: %s", status)

        try:
            with self.lock:
                if self.scheduler.playing and not self.paused:
                    mixed = self._render_song_block(frames)
                elif self.paused:
                    mixed = np.zeros(frames, dtype=np.float32)
                else:
                    mixed = self._render_freeplay_block(frames)

                mono = mixed if mixed.ndim == 1 else mixed.mean(axis=1)
                self._push_wave(self._wave_buf, mono)
                self.spectrum.update(mono)

                # Record if enabled
                if self.recorder.is_recording:
                    self.recorder.write(mixed)

                # Output
                outdata[:] = mixed if mixed.ndim == 2 and outdata.shape[1] == 2 else mono[:, None]

        except Exception as e:
            logger.exception("Error in audio callback: %s", e)
            outdata.fill(0)

    @staticmethod
    def _push_wave(target: np.ndarray, samples: np.ndarray) -> None:
        n = min(len(target), len(samples))
        if n:
            target[:-n] = target[n:]
            target[-n:] = samples[-n:]

    def get_channel_waveforms(self) -> dict[str, np.ndarray]:
        with self.lock:
            return {name: trace.copy() for name, trace in self._traces.items()}

    def _update_channel_meters(self, buffers: List[np.ndarray]):
        """Update per-channel peak VU meters (normalized to 0.0..1.0)."""
        for name, buf in zip(_CHANNEL_NAMES, buffers):
            if len(buf) > 0:
                scale = 127.0 if name == "dmc" else 15.0
                self._push_wave(self._traces[name], buf[-256:] / scale)
                peak = min(1.0, float(np.max(np.abs(buf))) / scale)
            else:
                peak = 0.0
            self._channel_levels[name] = max(peak, self._channel_levels[name] * 0.82)

    def _render_freeplay_block(self, frames: int) -> np.ndarray:
        """Render a block in interactive (keyboard/effects/arpeggiator) mode."""
        mixed = self._render_channels(frames, self._live_sample_clock, song=False)
        self._live_sample_clock += frames
        return mixed

    def _render_channels(self, frames: int, start: int, *, song: bool) -> np.ndarray:
        arp = len(self._arp_frequencies) >= 2
        if not song and not arp and not self.sfx_scheduler.has_pending:
            outputs = [ch.generate(frames) for ch in self.channels.channels]
        else:
            outputs = [np.empty(frames, dtype=np.float32) for _ in _CHANNEL_NAMES]
            written = 0
            while written < frames:
                cursor = start + written
                if song:
                    self.scheduler.apply_due(cursor, self.channels, self._takeover)
                    due = self.scheduler.peek_next_sample()
                else:
                    self.sfx_scheduler.apply_due(cursor, self.channels)
                    due = self.sfx_scheduler.peek_next_sample()
                count = frames - written
                if due is not None:
                    count = min(count, due - cursor)
                if arp:
                    count = min(count, max(1, round(self._arp_step_samples - self._arp_accum)))
                for channel, buf in zip(self.channels.channels, outputs):
                    buf[written:written + count] = channel.generate(count)
                written += count
                if arp:
                    self._arp_accum += count
                    if self._arp_accum >= self._arp_step_samples:
                        self._arp_accum -= self._arp_step_samples
                        self._arp_index = (self._arp_index + 1) % len(self._arp_frequencies)
                        ch = self.channels.get_channel(self._arp_channel)
                        if ch and hasattr(ch, "set_frequency"):
                            ch.set_frequency(self._arp_frequencies[self._arp_index])
        self._update_channel_meters(outputs)
        return self.mixer.mix(outputs, _CHANNEL_NAMES)

    def _loop_bounds(self) -> tuple[int, int]:
        if self._practice:
            factor = self.sample_rate / self.scheduler.speed
            return round(self._practice[0] * factor), round(self._practice[1] * factor)
        if self.scheduler.loop:
            return self.scheduler.loop_start_sample, self.scheduler.song_samples
        return self.scheduler.total_samples, self.scheduler.total_samples

    def _position_song(self, sample: int, *, reset_filters: bool = True) -> None:
        self.sample_position = sample
        self.channels.reset_all(preserve=self._takeover)
        self.scheduler.seek(sample)
        if reset_filters:
            self.mixer.reset()
        if self._native:
            self._native.seek(sample / self.sample_rate, self.scheduler.speed)
        else:
            self.scheduler.restore_active(sample, self.channels, skip=self._takeover)

    def _render_song_block(self, frames: int) -> np.ndarray:
        """Consume the remainder of a split callback on the next loop iteration."""
        start, end = self._loop_bounds()
        chunks = []
        remaining = frames
        while remaining:
            count = min(remaining, end - self.sample_position)
            if count > 0:
                if self._native:
                    mask = sum(1 << i for i, ch in enumerate(self.channels.channels) if not ch.enabled)
                    mixed = self.mixer.mix_native(self._native.render(count, mask))
                else:
                    mixed = self._render_channels(count, self.sample_position, song=True)
                chunks.append(mixed)
                self.sample_position += count
                remaining -= count
            if self.sample_position >= end:
                if start < end:
                    self._position_song(start, reset_filters=False)
                else:
                    self.stop_song()
                    if remaining:
                        shape = (remaining, 2) if self.mixer.profile == "studio" else (remaining,)
                        chunks.append(np.zeros(shape, dtype=np.float32))
                    break
        return chunks[0] if len(chunks) == 1 else np.concatenate(chunks)

    # -- Thread-safe live channel & SFX control ----------------------------

    def note_on(self, channel_name: str, frequency: float):
        """Play a note on a pitched channel (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if isinstance(channel, (PulseChannel, TriangleChannel)):
                if hasattr(channel, "sweep"):
                    channel.sweep.reset()
                channel.clear_modulation()
                channel.set_decay(None)
                channel.set_instrument(self._live_instrument)
                channel.set_frequency(frequency)

    def set_live_instrument(self, instrument: Instrument | None) -> None:
        with self.lock:
            self._live_instrument = instrument

    def instrument_preview(self, instrument: Instrument, tick: int = 0) -> np.ndarray:
        """Render a short A4 on an isolated voice, never on the playback channels."""
        voice = PulseChannel(self.sample_rate, region=self.get_region())
        voice.set_instrument(instrument)
        voice.set_frequency(440.0)
        frame = self.sample_rate / (50 if voice.region == "pal" else 60)
        samples = voice.generate(round((tick + 1) * frame))[-256:]
        return (samples - samples.mean()) / 7.5

    def noise_on(self, period: int, mode: Optional[str] = None,
                 duration: Optional[float] = None):
        """Trigger the noise channel at ``period`` (thread-safe)."""
        with self.lock:
            noise = self.channels.noise
            noise.set_period(period)
            if mode is not None:
                noise.set_mode(mode)
            noise.set_decay(None)
            noise.trigger(duration=duration)

    def dmc_on(self, sample_id: Optional[str] = None, duration: Optional[float] = None):
        """Trigger the DMC channel (thread-safe)."""
        with self.lock:
            if not sample_id and self.channels.dmc.sample_data is None:
                sample_id = next(iter(self.channels.dmc.sample_bank), None)
            self.channels.dmc.trigger(sample_id=sample_id, duration=duration)

    def dmc_samples(self) -> tuple[str, ...]:
        with self.lock:
            return tuple(self.channels.dmc.sample_bank)

    def note_off(self, channel_name: str):
        """Release the current note on ``channel_name`` (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel:
                channel.note_off()

    def trigger_sfx(self, steps: List[SFXStep]):
        """Schedule sample-accurate sound-effect steps inside the audio thread."""
        with self.lock:
            if not self.scheduler.playing:
                self.sfx_scheduler.schedule(steps, self._live_sample_clock, self.channels)

    def set_channel_enabled(self, channel_name: str, enabled: bool):
        """Enable or mute an individual channel (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel:
                was_enabled = channel.enabled
                channel.set_enabled(enabled)
                if enabled and not was_enabled and self.scheduler.playing:
                    self.scheduler.restore_active(
                        self.sample_position, self.channels, only=channel_name, skip=self._takeover
                    )

    def set_channel_duty_cycle(self, channel_name: str, duty_cycle: float):
        """Set pulse duty cycle (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel and hasattr(channel, "set_duty_cycle"):
                channel.set_duty_cycle(duty_cycle)

    def set_noise_mode(self, mode: str):
        """Set noise mode ('random' or 'periodic') (thread-safe)."""
        with self.lock:
            self.channels.noise.set_mode(mode)

    def set_noise_period(self, period: int):
        """Set noise period (0..15) (thread-safe)."""
        with self.lock:
            self.channels.noise.set_period(period)

    def set_arp_notes(self, channel_name: str, frequencies: List[float]):
        """Configure the 60 Hz chiptune arpeggiator note pool (thread-safe)."""
        with self.lock:
            self._arp_channel = channel_name
            self._arp_frequencies = [float(f) for f in frequencies if f > 0.0]
            self._arp_index = 0
            self._arp_accum = 0.0
            ch = self.channels.get_channel(channel_name)
            if ch is None:
                return
            if not self._arp_frequencies:
                ch.note_off()
            elif isinstance(ch, (PulseChannel, TriangleChannel)):
                ch.clear_modulation()
                ch.set_decay(None)
                ch.set_instrument(self._live_instrument)
                ch.set_frequency(self._arp_frequencies[0])

    def toggle_solo(self, channel_name: str) -> Optional[str]:
        """Solo ``channel_name`` (muting others), or unsolo if already soloed."""
        with self.lock:
            if self._solo_channel == channel_name:
                for name, was_enabled in self._pre_solo_enabled.items():
                    self.set_channel_enabled(name, was_enabled)
                self._solo_channel = None
                self._pre_solo_enabled.clear()
                return None

            if self._solo_channel is None:
                self._pre_solo_enabled = {
                    name: ch.enabled
                    for name, ch in zip(_CHANNEL_NAMES, self.channels.channels)
                }
            self._solo_channel = channel_name
            for name in _CHANNEL_NAMES:
                self.set_channel_enabled(name, name == channel_name)
            return self._solo_channel

    def set_region(self, region: str):
        """Switch APU timing region ('ntsc' or 'pal') live."""
        with self.lock:
            self.channels.set_region(region)

    def get_region(self) -> str:
        with self.lock:
            return self.channels.region

    def set_authentic_triangle(self, enabled: bool):
        """Toggle strict hardware triangle volume (fixed DAC 15 when True)."""
        with self.lock:
            self._triangle_preference = bool(enabled)
            self.channels.triangle.authentic_volume = enabled or self.mixer.profile == "authentic"

    def get_authentic_triangle(self) -> bool:
        with self.lock:
            return self.channels.triangle.authentic_volume

    def get_waveform_data(self, num_samples: int = 256) -> np.ndarray:
        """Return a trigger-stabilized slice of recent audio for oscilloscope display."""
        with self.lock:
            buf = self._wave_buf
            n = min(max(1, num_samples), len(buf))
            search_end = len(buf) - n
            if search_end > 1 and float(np.max(np.abs(buf))) > 1e-3:
                # Rising zero-crossing trigger stabilizes periodic NES waveforms.
                window = buf[:search_end]
                crossings = np.where((window[:-1] <= 0.0) & (window[1:] > 0.0))[0]
                if len(crossings) > 0:
                    start = int(crossings[-1]) + 1
                    return buf[start:start + n].copy()
            return buf[-n:].copy()

    def get_channel_states(self) -> Dict[str, dict]:
        """Return an atomic snapshot of all five channels for UI display."""
        with self.lock:
            states: Dict[str, dict] = {}
            for name in _CHANNEL_NAMES:
                ch = self.channels.get_channel(name)
                if ch is None:
                    continue
                active = ch.active
                states[name] = {
                    "frequency": getattr(ch, "frequency", 0.0) if active else 0.0,
                    "volume": ch.volume,
                    "duty_cycle": getattr(ch, "duty_cycle", 0.5),
                    "active": active,
                    "enabled": ch.enabled,
                    "solo": self._solo_channel == name,
                    "level_meter": self._channel_levels.get(name, 0.0),
                    "period": getattr(ch, "period", 8),
                    "mode": getattr(ch, "mode", "random"),
                    "has_sample": bool(
                        getattr(ch, "sample_bank", None) or getattr(ch, "sample_data", None) is not None
                    ),
                }
            return states

    def get_master_volume(self) -> float:
        with self.lock:
            return self.mixer.master_volume

    def set_profile(self, profile: str) -> None:
        if profile not in PROFILES:
            raise ValueError(f"Unknown profile: {profile}")
        with self.lock:
            self.mixer.profile = profile
            strict = profile == "authentic"
            self.channels.triangle.authentic_volume = strict or self._triangle_preference
            self.channels.set_strict(strict)
            self.mixer.reset()
            if self._song and not self._native:
                self.scheduler.load_song(self._song, strict=strict)
                if self.scheduler.playing:
                    self._position_song(self.sample_position)

    def get_profile(self) -> str:
        with self.lock:
            return self.mixer.profile

    def set_studio_control(self, name: str, value: float) -> None:
        with self.lock:
            stage = self.mixer.studio
            if name in stage.pan:
                stage.pan[name] = max(-1.0, min(1.0, value))
            elif name in ("bass", "treble"):
                setattr(stage, name, max(-12.0, min(12.0, value)))
            elif name in ("delay", "reverb"):
                setattr(stage, name, max(0.0, min(1.0, value)))
            else:
                raise ValueError(f"Unknown studio control: {name}")

    def studio_controls(self) -> dict[str, float]:
        with self.lock:
            stage = self.mixer.studio
            return {**stage.pan, "bass": stage.bass, "treble": stage.treble,
                    "delay": stage.delay, "reverb": stage.reverb}

    # -- Song playback control ---------------------------------------------

    def load_song(self, song: Song, native: NativeTrack | None = None):
        """Prepare samples before atomically installing a new score."""
        samples = {}
        for key, payload in song.samples.items():
            if isinstance(payload, SampleDefinition) and payload.dpcm_bytes is not None:
                samples[key] = decode_dpcm(
                    payload.dpcm_bytes, payload.initial_level, payload.rate_index,
                    self.sample_rate, song.region,
                )
            else:
                samples[key] = np.asarray(payload, dtype=np.float32)
        kit = drum_bank(self.sample_rate, song.region)
        with self.lock:
            self.stop_song()
            self._song, self._native = song, native
            self._practice = None
            self._solo_channel = None
            self._pre_solo_enabled.clear()
            self.sfx_scheduler.clear(self.channels)
            self.channels.set_region(song.region)
            for name, ch in zip(_CHANNEL_NAMES, self.channels.channels):
                data = song.channels.get(name)
                ch.set_enabled(data.enabled if data else True)
                ch.set_volume(data.volume if data else 0.8)
                if hasattr(ch, "set_duty_cycle"):
                    ch.set_duty_cycle(data.duty_cycle if data else 0.5)
                if hasattr(ch, "set_mode"):
                    ch.set_mode(data.mode if data else "random")
            dmc = self.channels.dmc
            dmc.clear_samples()
            dmc.sample_bank.update(samples)
            for key, pcm in kit.items():
                dmc.sample_bank.setdefault(key, pcm)
            self.scheduler.load_song(
                song, strict=self.mixer.profile == "authentic", native=native is not None
            )
            self.sample_position = 0

    def play_song(self, loop: bool = False):
        """Start song playback from the beginning."""
        with self.lock:
            self.sfx_scheduler.clear(self.channels)
            self._arp_frequencies.clear()
            self._takeover = None
            self.paused = False
            self.scheduler.start(loop)
            initial = self._loop_bounds()[0] if self._practice else 0
            if self._pending_seek is not None and not self._practice:
                initial = round(self._pending_seek * self.sample_rate / self.scheduler.speed)
            self._pending_seek = None
            self._position_song(initial)

    def stop_song(self):
        """Stop song playback and silence all channels."""
        with self.lock:
            self.scheduler.stop()
            self.paused = False
            self._pending_seek = None
            self._takeover = None
            self._arp_frequencies.clear()
            self.channels.reset_all()
            self.mixer.reset()
            for name in _CHANNEL_NAMES:
                self._traces[name].fill(0)
                self._channel_levels[name] = 0.0

    def set_takeover(self, name: str | None) -> None:
        """Route one score channel to the keyboard without disturbing the others."""
        with self.lock:
            if name is not None and (
                name not in _CHANNEL_NAMES or self._native or not self.scheduler.playing
            ):
                raise ValueError("Channel takeover requires a playing .nau song")
            previous = self._takeover
            if previous == name:
                return
            self._arp_frequencies.clear()
            if previous:
                self.channels.reset_all(only=previous)
                self.scheduler.restore_active(self.sample_position, self.channels, only=previous)
            self._takeover = name
            if name:
                self.channels.reset_all(only=name)

    def get_takeover(self) -> str | None:
        with self.lock:
            return self._takeover

    def set_practice_loop(self, start: float | None = None, end: float | None = None) -> None:
        """Loop a logical [A, B) range independently of the song's own loop."""
        with self.lock:
            if start is None and end is None:
                self._practice = None
                return
            if (start is None or end is None or not self._song or
                    not 0 <= start < end <= self._song.duration or end - start < 0.01):
                raise ValueError("Set A before B, at least 10 ms apart within this track")
            self._practice = start, end
            if self.scheduler.playing:
                self._position_song(self._loop_bounds()[0])

    def get_practice_loop(self) -> tuple[float, float] | None:
        with self.lock:
            return self._practice

    def pause_song(self):
        with self.lock:
            self.paused = True

    def resume_song(self):
        with self.lock:
            self.paused = False

    def seek_song(self, seconds: float):
        """Seek song playback to logical song position ``seconds``."""
        with self.lock:
            target = max(0, min(round(seconds / self.scheduler.speed * self.sample_rate),
                                self.scheduler.song_samples))
            if self._practice:
                a, b = self._loop_bounds()
                target = max(a, min(target, b - 1))
            if self.scheduler.playing:
                self._position_song(target)
            else:
                self.sample_position = target
                self.scheduler.seek(target)
                self._pending_seek = self.get_song_time()

    def set_song_loop(self, loop: bool):
        with self.lock:
            self.scheduler.loop = bool(loop)

    def set_playback_speed(self, speed: float) -> float:
        """Adjust song tempo multiplier (0.5x..2.0x) live without changing pitch."""
        with self.lock:
            if not math.isfinite(speed):
                raise ValueError("Speed must be finite")
            old_speed = self.scheduler.speed
            self.scheduler.set_speed(speed)
            new_speed = self.scheduler.speed
            if old_speed > 0 and self.scheduler.total_samples > 0:
                self.sample_position = min(
                    self.scheduler.total_samples,
                    int(round(self.sample_position * (old_speed / new_speed))),
                )
                if self.scheduler.playing and new_speed != old_speed:
                    self._position_song(self.sample_position)
                else:
                    self.scheduler.seek(self.sample_position)
            return new_speed

    def get_playback_speed(self) -> float:
        with self.lock:
            return self.scheduler.speed

    def is_song_playing(self) -> bool:
        with self.lock:
            return self.scheduler.playing

    def is_song_paused(self) -> bool:
        with self.lock:
            return self.paused

    def get_song_time(self) -> float:
        """Return logical song position in seconds (scaled back to 1.0x timeline)."""
        with self.lock:
            seconds = (self.sample_position / self.sample_rate) * self.scheduler.speed
            return min(seconds, self._song.duration) if self._song else seconds

    def get_song_progress(self) -> float:
        with self.lock:
            if self.scheduler.song_samples <= 0:
                return 0.0
            return min(self.sample_position / self.scheduler.song_samples, 1.0)

    def get_spectrum_data(self, num_bins: int = 32) -> np.ndarray:
        """Get current spectrum data for visualization."""
        with self.lock:
            return self.spectrum.get_spectrum(num_bins)

    def start_recording(self, filename: Optional[str] = None):
        """Start recording audio output."""
        with self.lock:
            self.recorder.start(filename)

    def stop_recording(self) -> Optional[str]:
        """Stop recording (detaching chunks under lock, writing WAV off-lock)."""
        with self.lock:
            detached = self.recorder.detach_recording()
        return self.recorder.save_detached(detached)

    def is_recording(self) -> bool:
        """Check if currently recording."""
        return self.recorder.is_recording

    def get_recording_duration(self) -> float:
        """Get current recording duration."""
        with self.lock:
            return self.recorder.get_duration()

    def set_master_volume(self, volume: float):
        """Set master output volume."""
        if not math.isfinite(volume):
            raise ValueError("Volume must be finite")
        with self.lock:
            self.mixer.set_master_volume(volume)

    def set_channel_volume(self, channel_name: str, volume: float):
        """Set individual channel volume."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel:
                channel.set_volume(volume)

    def reset_all_channels(self):
        """Reset all channels and cancel pending SFX."""
        with self.lock:
            self.sfx_scheduler.clear()
            self.channels.reset_all()

    def __enter__(self):
        """Context manager entry."""
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.stop()
