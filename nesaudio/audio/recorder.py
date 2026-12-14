"""
Audio recorder for saving output to WAV files
"""

from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np

from ..config import RECORDING_DIR, SAMPLE_RATE
from .wav_io import write_wav


class Recorder:
    """Records audio output to WAV files."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, output_dir: str = RECORDING_DIR):
        self.sample_rate = sample_rate
        self.output_dir = Path(output_dir)

        self.is_recording = False
        self.buffer: list[np.ndarray] = []
        self._sample_count = 0
        self.current_filename: Optional[str] = None

    def start(self, filename: Optional[str] = None):
        """Start recording into the in-memory chunk buffer."""
        if self.is_recording:
            return

        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            filename = f"recording_{timestamp}.wav"

        self.current_filename = filename
        self.buffer = []
        self._sample_count = 0
        self.is_recording = True

    def write(self, audio_data: np.ndarray):
        """Append audio samples while recording."""
        if self.is_recording and len(audio_data) > 0:
            self.buffer.append(audio_data.copy())
            self._sample_count += len(audio_data)

    def detach_recording(self) -> Optional[tuple[Path, list[np.ndarray]]]:
        """Stop recording and detach buffered chunks in O(1) for off-lock disk I/O."""
        if not self.is_recording:
            return None

        self.is_recording = False
        chunks = self.buffer
        filename = self.current_filename
        self.buffer = []
        self._sample_count = 0
        self.current_filename = None

        if not chunks or not filename:
            return None

        return self.output_dir / filename, chunks

    def save_detached(self, target: Optional[tuple[Path, list[np.ndarray]]]) -> Optional[str]:
        """Write previously detached chunks to disk (safe to call without audio lock)."""
        if target is None:
            return None
        filepath, chunks = target
        if any(block.ndim == 2 for block in chunks):
            chunks = [np.repeat(block[:, None], 2, axis=1) if block.ndim == 1 else block
                      for block in chunks]
        full_audio = np.concatenate(chunks)
        return write_wav(filepath, full_audio, self.sample_rate)

    def stop(self) -> Optional[str]:
        """Stop recording and save to a clipped 16-bit PCM WAV file."""
        return self.save_detached(self.detach_recording())

    def cancel(self):
        """Cancel recording without saving."""
        self.is_recording = False
        self.buffer = []
        self._sample_count = 0
        self.current_filename = None

    def get_duration(self) -> float:
        """Get current recording duration in seconds."""
        return self._sample_count / self.sample_rate

    def get_buffer_size_mb(self) -> float:
        """Get current buffer size in megabytes."""
        bytes_size = sum(block.nbytes for block in self.buffer)
        return bytes_size / (1024 * 1024)
