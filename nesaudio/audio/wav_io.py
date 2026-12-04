"""
Shared WAV file I/O helpers for recording and offline rendering.
"""

import wave
from pathlib import Path
from typing import Union

import numpy as np

from ..config import SAMPLE_RATE


def float32_to_pcm16(audio: np.ndarray) -> np.ndarray:
    """Clip float audio to [-1.0, 1.0] and convert to little-endian 16-bit PCM."""
    clipped = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    return np.round(clipped * 32767.0).astype("<i2")


def write_wav(path: Union[str, Path], audio: np.ndarray,
              sample_rate: int = SAMPLE_RATE) -> str:
    """Write a mono float32 audio array to a 16-bit PCM WAV file."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    pcm = float32_to_pcm16(audio)
    with wave.open(str(dest), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())
    return str(dest)
