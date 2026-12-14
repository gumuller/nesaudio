"""
Audio mixer combining the NES channels with the console's non-linear mixer.

The five channels are summed using Blargg's measured formula (see
:func:`nesaudio.audio.apu.mix_levels`) rather than a plain linear sum, then the
result is passed through the same analog filter chain the real hardware has:
two high-pass filters (90 Hz and 440 Hz) that remove the DAC's DC offset and a
14 kHz low-pass that rolls off the harsh top end.
"""

import numpy as np
from numpy.typing import NDArray
from scipy import signal
from typing import List, Optional

from . import apu
from ..config import SAMPLE_RATE

# Order the engine feeds channels in.
_CHANNEL_ORDER = ("pulse1", "pulse2", "triangle", "noise", "dmc")
PROFILES = ("classic", "authentic", "studio")

# Linear make-up gain applied after the (low-level, DC-removed) non-linear mix
# so a typical multi-channel song reaches a healthy listening level.  Applied
# before master volume and soft-limiting, it preserves channel balance.
_MAKEUP_GAIN = 4.0

# Soft-limiter knee: signals at or below this magnitude pass transparently;
# louder peaks saturate smoothly toward 1.0 instead of hard-clipping.
_LIMITER_THRESHOLD = 0.85


def _soft_limit(x: np.ndarray, threshold: float = _LIMITER_THRESHOLD) -> np.ndarray:
    """Transparent below ``threshold``; smooth tanh compression into [-1, 1] above."""
    headroom = 1.0 - threshold
    abs_x = np.abs(x)
    over = abs_x > threshold
    if not np.any(over):
        return x
    y = x.copy()
    excess = (abs_x[over] - threshold) / headroom
    y[over] = np.sign(x[over]) * (threshold + headroom * np.tanh(excess))
    return y


def _one_pole_highpass(cutoff: float, sample_rate: int):
    rc = 1.0 / (2.0 * np.pi * cutoff)
    r = rc / (rc + 1.0 / sample_rate)
    b = np.array([r, -r], dtype=np.float64)
    a = np.array([1.0, -r], dtype=np.float64)
    return b, a


def _one_pole_lowpass(cutoff: float, sample_rate: int):
    dt = 1.0 / sample_rate
    rc = 1.0 / (2.0 * np.pi * cutoff)
    alpha = dt / (rc + dt)
    b = np.array([alpha], dtype=np.float64)
    a = np.array([1.0, -(1.0 - alpha)], dtype=np.float64)
    return b, a


class _Delay:
    """Streaming stereo feedback line; state is independent of callback size."""

    def __init__(self, frames: int, feedback: float):
        self.buffer = np.zeros((max(1, frames), 2))
        self.feedback = feedback
        self.pos = 0

    def process(self, stereo: np.ndarray) -> np.ndarray:
        wet = np.empty_like(stereo)
        cursor = 0
        while cursor < len(stereo):
            count = min(len(stereo) - cursor, len(self.buffer) - self.pos)
            delayed = self.buffer[self.pos:self.pos + count]
            wet[cursor:cursor + count] = delayed
            delayed[:] = stereo[cursor:cursor + count] + delayed[:, ::-1] * self.feedback
            self.pos = (self.pos + count) % len(self.buffer)
            cursor += count
        return wet


class Studio:
    """Optional stereo stage after the two hardware-style mixes."""

    def __init__(self, sample_rate: int):
        self.pan = dict(zip(_CHANNEL_ORDER, (-0.55, 0.55, 0.0, 0.2, -0.1)))
        self.bass = 0.0
        self.treble = 0.0
        self.delay = 0.12
        self.reverb = 0.15
        self._eq = [_one_pole_lowpass(hz, sample_rate) for hz in (240, 4500)]
        self._state = np.zeros((2, 1, 2))
        self._echo = _Delay(round(0.235 * sample_rate), 0.32)
        self._room = [_Delay(round(t * sample_rate), 0.54) for t in (0.0311, 0.0437, 0.0533)]

    def reset(self) -> None:
        self._state.fill(0)
        for line in [self._echo, *self._room]:
            line.buffer.fill(0)
            line.pos = 0

    def process(self, stereo: np.ndarray) -> np.ndarray:
        result = stereo.astype(np.float64)
        for i, gain in enumerate((self.bass, self.treble)):
            low, self._state[i] = signal.lfilter(
                *self._eq[i], result, axis=0, zi=self._state[i]
            )
            result += (10 ** (gain / 20) - 1) * (low if i == 0 else result - low)
        dry = result.copy()
        result += self.delay * self._echo.process(dry)
        for line in self._room:
            result += self.reverb / len(self._room) * line.process(dry)
        return result


class Mixer:
    """Mixes the NES channels into a single filtered mono output."""

    def __init__(self, master_volume: float = 0.7, sample_rate: int = SAMPLE_RATE,
                 soft_limit: bool = True):
        self.master_volume = float(np.clip(master_volume, 0.0, 1.0))
        self.sample_rate = sample_rate
        self.soft_limit = soft_limit
        self.channel_volumes: dict[str, float] = {}

        # Approximate NES analog output filters (NESdev "APU Mixer").
        self._filters = [
            _one_pole_highpass(90.0, sample_rate),
            _one_pole_highpass(440.0, sample_rate),
            _one_pole_lowpass(14000.0, sample_rate),
        ]
        self.profile = "classic"
        self.studio = Studio(sample_rate)
        self.reset()

    def set_master_volume(self, volume: float):
        self.master_volume = float(np.clip(volume, 0.0, 1.0))

    def set_channel_volume(self, channel_name: str, volume: float):
        self.channel_volumes[channel_name] = float(np.clip(volume, 0.0, 1.0))

    def _apply_filters(self, x: np.ndarray, side: int = 0) -> np.ndarray:
        y = x.astype(np.float64)
        states = self._filter_states[side]
        for i, (b, a) in enumerate(self._filters):
            y, states[i] = signal.lfilter(b, a, y, zi=states[i])
        return y

    def mix(self, channel_outputs: List[np.ndarray],
            channel_names: Optional[List[str]] = None) -> np.ndarray:
        """
        Mix per-sample channel DAC levels into a filtered mono signal in [-1, 1].

        Args:
            channel_outputs: DAC-level arrays (pulse/triangle/noise in 0..15,
                dmc in 0..127).
            channel_names: Names aligned with ``channel_outputs``; defaults to
                the canonical pulse1/pulse2/triangle/noise/dmc order.
        """
        if not channel_outputs:
            return np.array([], dtype=np.float32)

        names = channel_names or list(_CHANNEL_ORDER[:len(channel_outputs)])
        max_len = max(len(arr) for arr in channel_outputs)

        levels: dict[str, NDArray[np.float32]] = {
            name: np.zeros(max_len, dtype=np.float32) for name in _CHANNEL_ORDER
        }
        for output, name in zip(channel_outputs, names):
            arr = np.asarray(output, dtype=np.float32)
            if len(arr) < max_len:
                arr = np.pad(arr, (0, max_len - len(arr)))
            trim = self.channel_volumes.get(name, 1.0)
            if name in levels:
                levels[name] = np.asarray(arr * trim, dtype=np.float32)

        if self.profile == "studio":
            sides = []
            for side, direction in enumerate((-1, 1)):
                panned = {
                    key: value * min(1.0, 1.0 + direction * self.studio.pan[key])
                    for key, value in levels.items()
                }
                sides.append(self._apply_filters(apu.mix_levels(**panned), side))
            mixed = self.studio.process(np.column_stack(sides))
        else:
            mixed = self._apply_filters(apu.mix_levels(**levels))
        return self._finish(mixed * _MAKEUP_GAIN)

    def mix_native(self, stereo: np.ndarray) -> np.ndarray:
        if self.profile == "studio":
            return self._finish(self.studio.process(stereo))
        return self._finish(stereo.mean(axis=1))

    def _finish(self, mixed: np.ndarray) -> np.ndarray:
        mixed = mixed * self.master_volume
        if self.soft_limit and self.profile != "authentic":
            mixed = _soft_limit(mixed)
        np.clip(mixed, -1.0, 1.0, out=mixed)
        return mixed.astype(np.float32)

    def reset(self):
        """Clear the filter memory (e.g. between songs)."""
        self._filter_states = [
            [np.zeros(max(len(a), len(b)) - 1) for b, a in self._filters] for _ in range(2)
        ]
        self.studio.reset()
