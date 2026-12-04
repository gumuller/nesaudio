"""
NES APU (2A03) hardware constants and DSP helpers.

This module centralizes the authentic hardware numbers used across the
synthesis code so every channel and the mixer agree on the same reference:

* NTSC CPU clock and the pulse/triangle timer -> frequency relationship
* The noise channel period lookup table (CPU cycles per LFSR shift)
* The non-linear channel mixer (Blargg's formula from the NESdev wiki)
* The 4-bit volume DAC and the 32-step triangle staircase
* A band-limited step (PolyBLEP) helper for alias-reduced square waves

References (NESdev wiki): APU_Pulse, APU_Triangle, APU_Noise, APU_Mixer.
"""

import numpy as np

# --- Master timing -----------------------------------------------------------

# 2A03 / 2A07 CPU clocks in Hz. Both pulse and triangle timers derive from this.
CPU_CLOCK_NTSC = 1_789_773.0
CPU_CLOCK_PAL = 1_662_607.0

# APU Frame Counter quarter-frame clock rates (envelopes run at 1x, sweeps at 0.5x).
FRAME_COUNTER_HZ_NTSC = 240.0
FRAME_COUNTER_HZ_PAL = 200.0

# Pulse channel:    f = CPU / (16 * (t + 1)),  t is an 11-bit timer (0..2047)
# Triangle channel: f = CPU / (32 * (t + 1)),  t is an 11-bit timer (0..2047)
PULSE_TIMER_DIVIDER = 16.0
TRIANGLE_TIMER_DIVIDER = 32.0
TIMER_MAX = 2047

# On real hardware a pulse channel is silenced when its timer period is below 8.
PULSE_MIN_TIMER = 8

# --- Volume DAC --------------------------------------------------------------

# 4-bit volume: channels output an integer level in [0, 15].
VOLUME_LEVELS = 16
MAX_VOLUME = 15

# --- Noise channel -----------------------------------------------------------

# Number of CPU cycles between LFSR shifts for each of the 16 period settings.
# Lower index -> shorter period -> higher noise pitch.
NOISE_PERIOD_TABLE = [
    4, 8, 16, 32, 64, 96, 128, 160,
    202, 254, 380, 508, 762, 1016, 2034, 4068,
]

NOISE_PERIOD_TABLE_PAL = [
    4, 8, 14, 30, 60, 88, 118, 148,
    188, 236, 354, 472, 708, 944, 1890, 3778,
]

# --- DMC channel -------------------------------------------------------------

# CPU cycles per 1-bit delta output step (NTSC / PAL, rate index 0..15).
DMC_RATE_TABLE_NTSC = [
    428, 380, 340, 320, 286, 254, 226, 214,
    190, 160, 142, 128, 106, 84, 72, 54,
]

DMC_RATE_TABLE_PAL = [
    398, 354, 316, 298, 276, 236, 210, 198,
    176, 148, 132, 118, 98, 78, 66, 50,
]


def region_clock(region: str = "ntsc") -> float:
    """Return the NES CPU clock frequency in Hz for 'ntsc' or 'pal'."""
    r = region.lower()
    if r == "pal":
        return CPU_CLOCK_PAL
    if r == "ntsc":
        return CPU_CLOCK_NTSC
    raise ValueError(f"Unsupported NES region: {region!r} (expected 'ntsc' or 'pal')")


def region_frame_rate(region: str = "ntsc") -> float:
    """Return the APU quarter-frame rate in Hz for 'ntsc' or 'pal'."""
    r = region.lower()
    if r == "pal":
        return FRAME_COUNTER_HZ_PAL
    if r == "ntsc":
        return FRAME_COUNTER_HZ_NTSC
    raise ValueError(f"Unsupported NES region: {region!r} (expected 'ntsc' or 'pal')")


def noise_period_table(region: str = "ntsc") -> list[int]:
    """Return the 16-entry noise period lookup table for 'ntsc' or 'pal'."""
    r = region.lower()
    if r == "pal":
        return NOISE_PERIOD_TABLE_PAL
    if r == "ntsc":
        return NOISE_PERIOD_TABLE
    raise ValueError(f"Unsupported NES region: {region!r} (expected 'ntsc' or 'pal')")


def dmc_rate_table(region: str = "ntsc") -> list[int]:
    """Return the 16-entry DMC period lookup table for 'ntsc' or 'pal'."""
    r = region.lower()
    if r == "pal":
        return DMC_RATE_TABLE_PAL
    if r == "ntsc":
        return DMC_RATE_TABLE_NTSC
    raise ValueError(f"Unsupported NES region: {region!r} (expected 'ntsc' or 'pal')")


def decode_dpcm(data: bytes, initial_level: int = 64, rate_index: int = 15,
                sample_rate: int = 44100, region: str = "ntsc") -> np.ndarray:
    """Decode NES 1-bit DPCM bytes into a normalized [-1, 1] PCM array.

    Bits are read LSB-first per byte: bit 1 adds +2 (capped at 127), bit 0
    subtracts 2 (floored at 0). The resulting hardware-rate step stream is
    resampled to ``sample_rate`` using zero-order hold (sample-and-hold),
    matching the 2A03 DAC staircase.
    """
    if not data:
        return np.zeros(0, dtype=np.float32)

    level = int(np.clip(initial_level, 0, 127))
    bits_count = len(data) * 8
    raw_levels = np.empty(bits_count, dtype=np.float32)
    idx = 0
    for byte in data:
        for bit in range(8):
            if (byte >> bit) & 1:
                if level <= 125:
                    level += 2
            else:
                if level >= 2:
                    level -= 2
            raw_levels[idx] = level
            idx += 1

    cpu = region_clock(region)
    period = dmc_rate_table(region)[int(np.clip(rate_index, 0, 15))]
    dpcm_rate = cpu / period
    out_len = max(1, int(round(bits_count * sample_rate / dpcm_rate)))
    src_indices = np.clip(
        np.floor(np.arange(out_len, dtype=np.float64) * (dpcm_rate / sample_rate)).astype(np.int64),
        0, bits_count - 1,
    )
    # Normalize 0..127 -> -1.0..1.0 so DMCChannel maps it cleanly back to 0..127.
    return ((raw_levels[src_indices] / 63.5) - 1.0).astype(np.float32)

# --- Non-linear mixer constants (NESdev "APU Mixer") -------------------------

_PULSE_NUM = 95.88
_PULSE_DEN = 8128.0
_PULSE_OFFSET = 100.0

_TND_NUM = 159.79
_TND_TRIANGLE_DEN = 8227.0
_TND_NOISE_DEN = 12241.0
_TND_DMC_DEN = 22638.0
_TND_OFFSET = 100.0


def pulse_timer(frequency: float, cpu_clock: float = CPU_CLOCK_NTSC) -> int:
    """Return the 11-bit pulse timer period closest to ``frequency``."""
    if frequency <= 0:
        return TIMER_MAX
    t = int(round(cpu_clock / (PULSE_TIMER_DIVIDER * frequency) - 1.0))
    return int(np.clip(t, 0, TIMER_MAX))


def triangle_timer(frequency: float, cpu_clock: float = CPU_CLOCK_NTSC) -> int:
    """Return the 11-bit triangle timer period closest to ``frequency``."""
    if frequency <= 0:
        return TIMER_MAX
    t = int(round(cpu_clock / (TRIANGLE_TIMER_DIVIDER * frequency) - 1.0))
    return int(np.clip(t, 0, TIMER_MAX))


def quantize_pulse_frequency(frequency: float, cpu_clock: float = CPU_CLOCK_NTSC) -> float:
    """Snap ``frequency`` to the nearest pitch a real NES pulse channel can make.

    Returns 0.0 when the note falls outside the channel's playable range (the
    hardware mutes the channel for timer periods below :data:`PULSE_MIN_TIMER`).
    """
    if frequency <= 0:
        return 0.0
    t = pulse_timer(frequency, cpu_clock)
    if t < PULSE_MIN_TIMER:
        return 0.0
    return cpu_clock / (PULSE_TIMER_DIVIDER * (t + 1))


def quantize_triangle_frequency(frequency: float, cpu_clock: float = CPU_CLOCK_NTSC) -> float:
    """Snap ``frequency`` to the nearest pitch a real NES triangle can make."""
    if frequency <= 0:
        return 0.0
    t = triangle_timer(frequency, cpu_clock)
    return cpu_clock / (TRIANGLE_TIMER_DIVIDER * (t + 1))


def volume_to_level(volume: float) -> int:
    """Convert a 0.0..1.0 volume into a 4-bit (0..15) DAC level."""
    return int(np.clip(round(volume * MAX_VOLUME), 0, MAX_VOLUME))


# 32-entry triangle staircase: 15,14,...,1,0,0,1,...,14,15 (values 0..15).
TRIANGLE_STEPS = np.array(
    list(range(15, -1, -1)) + list(range(0, 16)), dtype=np.float32
)


def polyblep(t: np.ndarray, dt: float) -> np.ndarray:
    """PolyBLEP residual used to band-limit a hard step at phase wrap ``t == 0``.

    ``t`` is the fractional phase in cycles [0, 1) and ``dt`` is the per-sample
    phase increment.  Subtracting/adding this correction around each edge of a
    naive square wave removes most of the aliasing that a raw comparator
    produces at 44.1 kHz, matching what a real (heavily filtered) NES sounds
    like far better than point sampling.
    """
    out = np.zeros_like(t)
    if dt <= 0.0:
        return out

    # Just after a rising discontinuity (t in [0, dt)).
    mask = t < dt
    x = t[mask] / dt
    out[mask] = x + x - x * x - 1.0

    # Just before the discontinuity wraps (t in (1 - dt, 1)).
    mask = t > (1.0 - dt)
    x = (t[mask] - 1.0) / dt
    out[mask] = x * x + x + x + 1.0

    return out


def mix_levels(pulse1: np.ndarray, pulse2: np.ndarray, triangle: np.ndarray,
               noise: np.ndarray, dmc: np.ndarray) -> np.ndarray:
    """Combine per-sample channel DAC levels with the NES non-linear mixer.

    Inputs are amplitude arrays: pulse/triangle/noise in [0, 15] and dmc in
    [0, 127].  Returns a mono signal in roughly [0, 1] (still DC-offset; the
    caller is expected to high-pass it, as the real console does).
    """
    p_sum = pulse1 + pulse2
    pulse_out = np.where(
        p_sum > 0.0,
        _PULSE_NUM / (_PULSE_DEN / np.where(p_sum > 0.0, p_sum, 1.0) + _PULSE_OFFSET),
        0.0,
    )

    tnd = (triangle / _TND_TRIANGLE_DEN
           + noise / _TND_NOISE_DEN
           + dmc / _TND_DMC_DEN)
    tnd_out = np.where(
        tnd > 0.0,
        _TND_NUM / (1.0 / np.where(tnd > 0.0, tnd, 1.0) + _TND_OFFSET),
        0.0,
    )

    return (pulse_out + tnd_out).astype(np.float32)
