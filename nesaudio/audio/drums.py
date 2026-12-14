"""Original synthesized kit, encoded as NES single-bit delta samples."""

from functools import lru_cache

import numpy as np

from . import apu

DRUMS = ("kick", "snare", "hat", "tom", "clap", "zap")


@lru_cache(maxsize=2)
def drum_kit(region: str) -> dict[str, bytes]:
    rate = apu.region_clock(region) / apu.dmc_rate_table(region)[15]
    rng = np.random.default_rng(203)
    kit = {}
    for name, seconds, frequency, sweep, noise in (
        ("kick", 0.19, 48, 190, 0.04),
        ("snare", 0.145, 175, 115, 0.68),
        ("hat", 0.052, 3500, 0, 0.92),
        ("tom", 0.205, 104, 124, 0.06),
        ("clap", 0.14, 470, 0, 0.95),
        ("zap", 0.115, 170, 1200, 0.02),
    ):
        t = np.arange(int(rate * seconds) // 8 * 8) / rate
        phase = frequency * t + sweep * 0.025 * (1 - np.exp(-t / 0.025))
        raw = (1 - noise) * np.sin(2 * np.pi * phase) + noise * rng.uniform(-1, 1, t.size)
        if name == "clap":
            raw *= 0.65 + 0.35 * np.cos(2 * np.pi * 80 * t)
        target = 64 + 58 * raw * np.exp(-5 * t / seconds)
        bits = bytearray(len(t) // 8)
        level = 64
        for i, value in enumerate(target):
            if value > level:
                bits[i // 8] |= 1 << (i % 8)
                level += 2
            else:
                level -= 2
        kit[name] = bytes(bits)
    return kit


@lru_cache(maxsize=8)
def drum_bank(sample_rate: int, region: str) -> dict[str, np.ndarray]:
    return {
        name: apu.decode_dpcm(data, sample_rate=sample_rate, region=region)
        for name, data in drum_kit(region).items()
    }
