"""
Music player integrating the sample-accurate scheduler with the audio engine.
"""

from typing import Optional

import numpy as np

from .parser import NAUParser, SampleDefinition, Song


class MusicPlayer:
    """Music player for .nau files."""

    def __init__(self, audio_engine):
        """
        Initialize music player.

        Args:
            audio_engine: AudioEngine instance
        """
        self.audio_engine = audio_engine
        self.parser = NAUParser()
        self.current_song: Optional[Song] = None
        self.current_file: Optional[str] = None

    def load(self, filepath: str):
        """
        Load a .nau file and hand it to the engine's scheduler (thread-safe).

        Args:
            filepath: Path to .nau file

        Raises:
            FileNotFoundError: If file doesn't exist
            ValueError: If file is invalid
        """
        song = self.parser.parse(filepath)
        self.current_song = song
        self.current_file = filepath

        with self.audio_engine.lock:
            self.audio_engine.channels.set_region(song.region)

            # Configure channel defaults (per-note values still override at play time).
            for channel_name, channel_data in song.channels.items():
                channel = self.audio_engine.channels.get_channel(channel_name)
                if channel:
                    channel.set_enabled(channel_data.enabled)
                    channel.set_volume(channel_data.volume)
                    if hasattr(channel, "set_duty_cycle"):
                        channel.set_duty_cycle(channel_data.duty_cycle)
                    if hasattr(channel, "set_mode"):
                        channel.set_mode(channel_data.mode)

            # Load all defined DMC samples into the DMC sample bank.
            dmc_channel = self.audio_engine.channels.dmc
            dmc_channel.clear_samples()
            if song.samples:
                for sample_id, payload in song.samples.items():
                    if isinstance(payload, SampleDefinition) and payload.dpcm_bytes is not None:
                        dmc_channel.load_dpcm(
                            payload.dpcm_bytes,
                            sample_id=sample_id,
                            rate_index=payload.rate_index,
                            initial_level=payload.initial_level,
                        )
                    else:
                        dmc_channel.load_sample(
                            np.asarray(payload, dtype=np.float32),
                            sample_id=sample_id,
                        )

            self.audio_engine.load_song(song)

    def play(self, loop: bool = False):
        """Start playing the loaded song."""
        if not self.current_song:
            return
        self.audio_engine.play_song(loop)

    def pause(self):
        """Pause playback."""
        self.audio_engine.pause_song()

    def resume(self):
        """Resume playback."""
        self.audio_engine.resume_song()

    def stop(self):
        """Stop playback."""
        self.audio_engine.stop_song()

    def seek(self, seconds: float):
        """Seek playback position to ``seconds``."""
        self.audio_engine.seek_song(seconds)

    def set_loop(self, loop: bool):
        """Toggle song looping."""
        self.audio_engine.set_song_loop(loop)

    def set_speed(self, speed: float) -> float:
        """Adjust playback speed multiplier (0.5x..2.0x)."""
        return self.audio_engine.set_playback_speed(speed)

    def get_speed(self) -> float:
        """Get current playback speed multiplier."""
        return self.audio_engine.get_playback_speed()

    def update(self):
        """
        Kept for backwards compatibility.

        Triggering is now sample-accurate and handled inside the audio callback,
        so callers no longer need to poll this method; it is a no-op.
        """
        return

    def is_playing(self) -> bool:
        """Check if currently playing."""
        return self.audio_engine.is_song_playing()

    def is_paused(self) -> bool:
        """Check if currently paused."""
        return self.audio_engine.is_song_paused()

    def get_progress(self) -> float:
        """Get playback progress (0.0 to 1.0)."""
        return self.audio_engine.get_song_progress()

    def get_current_time(self) -> float:
        """Get current playback time in seconds."""
        return self.audio_engine.get_song_time()

    def get_duration(self) -> float:
        """Get total song duration in seconds."""
        return self.current_song.duration if self.current_song else 0.0

    def get_song_info(self) -> dict:
        """Get information about the current song."""
        if not self.current_song:
            return {}

        return {
            "title": self.current_song.title,
            "composer": self.current_song.composer,
            "tempo": self.current_song.tempo,
            "time_signature": self.current_song.time_signature,
            "duration": self.current_song.duration,
            "region": self.current_song.region,
            "file": self.current_file,
        }
