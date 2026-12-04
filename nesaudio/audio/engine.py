"""
Main audio engine with sounddevice integration
"""

import logging
import threading
from typing import TYPE_CHECKING, Dict, List, Optional

import numpy as np

from ..config import BUFFER_SIZE, SAMPLE_RATE
from .channels import ChannelManager
from .mixer import Mixer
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
        self.sample_rate = sample_rate
        self.buffer_size = buffer_size

        # Audio components
        self.channels = ChannelManager(
            sample_rate, region=region, authentic_triangle=authentic_triangle
        )
        self.mixer = Mixer(master_volume=0.7, sample_rate=sample_rate)
        self.spectrum = SpectrumAnalyzer(sample_rate)
        self.recorder = Recorder(sample_rate)

        # Sample-accurate song playback & SFX (driven from the audio callback).
        self.scheduler = EventScheduler(sample_rate)
        self.sfx_scheduler = SFXScheduler(sample_rate)
        self.sample_position = 0
        self._live_sample_clock = 0
        self.paused = False

        # Oscilloscope ring buffer & per-channel VU peak meters.
        self._wave_buf = np.zeros(2048, dtype=np.float32)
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
            from sounddevice import OutputStream

            self.stream = OutputStream(
                samplerate=self.sample_rate,
                blocksize=self.buffer_size,
                channels=1,  # Mono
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

                # Ensure mixed output is exactly frames length
                if len(mixed) > frames:
                    mixed = mixed[:frames]
                elif len(mixed) < frames:
                    mixed = np.pad(mixed, (0, frames - len(mixed)))

                # Update oscilloscope ring buffer (zero-allocation shift)
                n = len(mixed)
                if n >= len(self._wave_buf):
                    self._wave_buf[:] = mixed[-len(self._wave_buf):]
                elif n > 0:
                    self._wave_buf[:-n] = self._wave_buf[n:]
                    self._wave_buf[-n:] = mixed

                # Update spectrum analyzer
                self.spectrum.update(mixed)

                # Record if enabled
                if self.recorder.is_recording:
                    self.recorder.write(mixed)

                # Output
                outdata[:, 0] = mixed

        except Exception as e:
            logger.exception("Error in audio callback: %s", e)
            outdata.fill(0)

    def _update_channel_meters(self, buffers: List[np.ndarray]):
        """Update per-channel peak VU meters (normalized to 0.0..1.0)."""
        for name, buf in zip(_CHANNEL_NAMES, buffers):
            if len(buf) > 0:
                scale = 127.0 if name == "dmc" else 15.0
                peak = min(1.0, float(np.max(np.abs(buf))) / scale)
            else:
                peak = 0.0
            self._channel_levels[name] = max(peak, self._channel_levels[name] * 0.82)

    def _render_freeplay_block(self, frames: int) -> np.ndarray:
        """Render a block in interactive (keyboard/effects/arpeggiator) mode."""
        # Tick 60 Hz chiptune arpeggiator when 2+ chord notes are held.
        if len(self._arp_frequencies) >= 2:
            channel_buffers = {name: np.zeros(frames, dtype=np.float32) for name in _CHANNEL_NAMES}
            written = 0
            arp_ch = self.channels.get_channel(self._arp_channel)
            while written < frames:
                until_tick = max(1, int(round(self._arp_step_samples - self._arp_accum)))
                segment = min(frames - written, until_tick)
                if self.sfx_scheduler.has_pending:
                    self.sfx_scheduler.apply_due(self._live_sample_clock + written, self.channels)
                for ch, name in zip(self.channels.channels, _CHANNEL_NAMES):
                    channel_buffers[name][written:written + segment] = ch.generate(segment)
                written += segment
                self._arp_accum += segment
                if self._arp_accum >= self._arp_step_samples and arp_ch and hasattr(arp_ch, "set_frequency"):
                    self._arp_accum -= self._arp_step_samples
                    self._arp_index = (self._arp_index + 1) % len(self._arp_frequencies)
                    arp_ch.set_frequency(self._arp_frequencies[self._arp_index])
            self._live_sample_clock += frames
            buf_list = [channel_buffers[name] for name in _CHANNEL_NAMES]
            self._update_channel_meters(buf_list)
            return self.mixer.mix(buf_list, _CHANNEL_NAMES)

        if not self.sfx_scheduler.has_pending:
            outputs = [ch.generate(frames) for ch in self.channels.channels]
            self._live_sample_clock += frames
            self._update_channel_meters(outputs)
            return self.mixer.mix(outputs, _CHANNEL_NAMES)

        channel_buffers = {name: np.zeros(frames, dtype=np.float32) for name in _CHANNEL_NAMES}
        block_start = self._live_sample_clock
        cursor = block_start
        written = 0

        while written < frames:
            self.sfx_scheduler.apply_due(cursor, self.channels)

            next_sample = self.sfx_scheduler.peek_next_sample()
            if next_sample is None or next_sample >= block_start + frames:
                segment = frames - written
            else:
                segment = min(frames - written, max(1, next_sample - cursor))

            for channel, name in zip(self.channels.channels, _CHANNEL_NAMES):
                channel_buffers[name][written:written + segment] = channel.generate(segment)

            cursor += segment
            written += segment

        self._live_sample_clock += frames
        buf_list = [channel_buffers[name] for name in _CHANNEL_NAMES]
        self._update_channel_meters(buf_list)
        return self.mixer.mix(buf_list, _CHANNEL_NAMES)

    def _render_song_block(self, frames: int) -> np.ndarray:
        """
        Render a block during song playback, splitting it at event boundaries so
        every note onset lands on its exact sample.
        """
        outputs = {name: np.zeros(frames, dtype=np.float32) for name in _CHANNEL_NAMES}
        block_start = self.sample_position
        cursor = block_start
        written = 0

        while written < frames:
            self.scheduler.apply_due(cursor, self.channels)

            next_sample = self.scheduler.peek_next_sample()
            if next_sample is None or next_sample >= block_start + frames:
                segment = frames - written
            else:
                segment = min(frames - written, max(1, next_sample - cursor))

            for channel, name in zip(self.channels.channels, _CHANNEL_NAMES):
                outputs[name][written:written + segment] = channel.generate(segment)

            cursor += segment
            written += segment

        buf_list = [outputs[name] for name in _CHANNEL_NAMES]
        self._update_channel_meters(buf_list)
        mixed = self.mixer.mix(buf_list, _CHANNEL_NAMES)
        self.sample_position += frames

        # End-of-song / loop handling at block granularity.
        if self.sample_position >= self.scheduler.total_samples:
            if self.scheduler.loop:
                loop_pos = self.scheduler.loop_start_sample
                self.sample_position = loop_pos
                self.scheduler.seek(loop_pos)
                self.channels.reset_all()
                self.mixer.reset()
            else:
                self.scheduler.stop()

        return mixed

    # -- Thread-safe live channel & SFX control ----------------------------

    def note_on(self, channel_name: str, frequency: float):
        """Play a note on a pitched channel (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel and hasattr(channel, "set_frequency"):
                if hasattr(channel, "sweep"):
                    channel.sweep.reset()
                channel.set_decay(None)
                channel.set_frequency(frequency)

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
            self.channels.dmc.trigger(sample_id=sample_id, duration=duration)

    def note_off(self, channel_name: str):
        """Release the current note on ``channel_name`` (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel:
                channel.note_off()

    def trigger_sfx(self, steps: List[SFXStep]):
        """Schedule sample-accurate sound-effect steps inside the audio thread."""
        with self.lock:
            self.sfx_scheduler.schedule(steps, self._live_sample_clock, self.channels)

    def set_channel_enabled(self, channel_name: str, enabled: bool):
        """Enable or mute an individual channel (thread-safe)."""
        with self.lock:
            channel = self.channels.get_channel(channel_name)
            if channel:
                channel.set_enabled(enabled)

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
            elif hasattr(ch, "set_frequency"):
                ch.set_decay(None)
                ch.set_frequency(self._arp_frequencies[0])

    def toggle_solo(self, channel_name: str) -> Optional[str]:
        """Solo ``channel_name`` (muting others), or unsolo if already soloed."""
        with self.lock:
            if self._solo_channel == channel_name:
                for name, was_enabled in self._pre_solo_enabled.items():
                    ch = self.channels.get_channel(name)
                    if ch:
                        ch.set_enabled(was_enabled)
                self._solo_channel = None
                self._pre_solo_enabled.clear()
                return None

            if self._solo_channel is None:
                self._pre_solo_enabled = {
                    name: ch.enabled
                    for name, ch in zip(_CHANNEL_NAMES, self.channels.channels)
                }
            self._solo_channel = channel_name
            for name, ch in zip(_CHANNEL_NAMES, self.channels.channels):
                ch.set_enabled(name == channel_name)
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
            self.channels.triangle.authentic_volume = bool(enabled)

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

    # -- Song playback control ---------------------------------------------

    def load_song(self, song):
        """Load a parsed Song for sample-accurate playback."""
        with self.lock:
            self.sfx_scheduler.clear()
            if hasattr(song, "region"):
                self.channels.set_region(song.region)
            self.scheduler.load_song(song)
            self.sample_position = 0

    def play_song(self, loop: bool = False):
        """Start song playback from the beginning."""
        with self.lock:
            self.sfx_scheduler.clear()
            self.channels.reset_all()
            self.mixer.reset()
            self.sample_position = 0
            self.paused = False
            self.scheduler.start(loop)

    def stop_song(self):
        """Stop song playback and silence all channels."""
        with self.lock:
            self.scheduler.stop()
            self.paused = False
            self.channels.reset_all()

    def pause_song(self):
        with self.lock:
            self.paused = True

    def resume_song(self):
        with self.lock:
            self.paused = False

    def seek_song(self, seconds: float):
        """Seek song playback to logical song position ``seconds``."""
        with self.lock:
            speed = self.scheduler.speed if self.scheduler.speed > 0 else 1.0
            target = max(
                0,
                min(int(round((seconds / speed) * self.sample_rate)), self.scheduler.total_samples),
            )
            self.sample_position = target
            self.channels.reset_all()
            self.scheduler.seek(target)

    def set_song_loop(self, loop: bool):
        with self.lock:
            self.scheduler.loop = bool(loop)

    def set_playback_speed(self, speed: float) -> float:
        """Adjust song tempo multiplier (0.5x..2.0x) live without changing pitch."""
        with self.lock:
            old_speed = self.scheduler.speed
            self.scheduler.set_speed(speed)
            new_speed = self.scheduler.speed
            if old_speed > 0 and self.scheduler.total_samples > 0:
                self.sample_position = min(
                    self.scheduler.total_samples,
                    int(round(self.sample_position * (old_speed / new_speed))),
                )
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
            return (self.sample_position / self.sample_rate) * self.scheduler.speed

    def get_song_progress(self) -> float:
        with self.lock:
            if self.scheduler.total_samples <= 0:
                return 0.0
            return min(self.sample_position / self.scheduler.total_samples, 1.0)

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
