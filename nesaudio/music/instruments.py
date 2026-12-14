"""Named, frame-stepped instruments shared by scores and live play."""

import math
from dataclasses import asdict, dataclass

from ..config import NES_PULSE_DUTY_CYCLES


@dataclass(frozen=True)
class Instrument:
    duty: tuple[float, ...] = ()
    envelope: tuple[int, ...] = ()
    decay: float = 0.0
    vibrato_depth: float = 0.0
    vibrato_rate: float = 0.0
    vibrato_delay: float = 0.0

    @classmethod
    def parse(cls, data: dict) -> "Instrument":
        if not isinstance(data, dict):
            raise ValueError("Instrument must be a mapping")
        duty = data.get("duty", [])
        envelope = data.get("envelope", [])
        if not isinstance(duty, list) or any(v not in NES_PULSE_DUTY_CYCLES for v in duty):
            raise ValueError("Instrument duty must be a sequence of NES duty cycles")
        if not isinstance(envelope, list) or any(
            type(v) is not int or not 0 <= v <= 15 for v in envelope
        ):
            raise ValueError("Instrument envelope must contain integers in 0..15")
        params = {}
        for name in ("decay", "vibrato_depth", "vibrato_rate", "vibrato_delay"):
            value = float(data.get(name, 0))
            if not math.isfinite(value) or value < 0 or (name == "vibrato_depth" and value > 24):
                raise ValueError(f"Invalid instrument {name}")
            params[name] = value
        return cls(tuple(duty), tuple(envelope), **params)

    def to_dict(self) -> dict:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items() if v}


PRESETS = {
    "lead": Instrument((0.125, 0.25, 0.5), (15, 14, 13, 12), 0.0, 0.22, 5.5, 0.14),
    "bass": Instrument((0.5, 0.25), (15, 15, 14, 13, 12, 11)),
    "pluck": Instrument((0.25, 0.125), (15, 12, 10, 9, 8, 7, 6), 0.32),
    "brass": Instrument((0.5, 0.5, 0.25), (6, 10, 15, 14, 13), 0.0, 0.12, 6, 0.2),
    "echo": Instrument((0.125,), (14, 12, 6, 0, 0, 6, 5, 3, 0), 0.5),
}
