"""Four-beat patterns. A track is sixteen space-separated note[:patch][:effect] cells."""

from typing import Any

from ..audio.drums import DRUMS
from .pitch import pitch_to_hz

TRACKS = ("pulse1", "pulse2", "triangle", "noise", "dmc")
STEPS = 16
EFFECTS = ("", "accent", "short", "slide", "vib", "tie")
DEFAULTS: dict[str, dict[str, Any]] = {
    "pulse1": {"duty_cycle": 0.25, "volume": 0.85},
    "pulse2": {"duty_cycle": 0.5, "volume": 0.55},
    "triangle": {"volume": 0.78},
    "noise": {"volume": 0.45},
    "dmc": {"volume": 0.8},
}


def unpack_cell(cell: str) -> tuple[str, str, str]:
    value, _, rest = cell.partition(":")
    patch, _, effect = rest.partition(":")
    if not value or effect not in EFFECTS:
        raise ValueError(f"Invalid tracker cell {cell!r}")
    return value, patch, effect


def expand_tracker(tracker: dict, tempo: float) -> dict:
    """Expand the pattern order into ordinary beat-grid data for the normal parser."""
    if not isinstance(tracker, dict):
        raise ValueError("tracker must be a mapping")
    patterns = tracker.get("patterns")
    order = tracker.get("order")
    if not isinstance(patterns, dict) or not isinstance(order, list) or not order:
        raise ValueError("Tracker needs named patterns and a nonempty order")
    channels = {k: {**v, "samples" if k == "dmc" else "notes": []} for k, v in DEFAULTS.items()}
    sections = []
    for bar, name in enumerate(order):
        if not isinstance(name, str) or not isinstance(patterns.get(name), dict):
            raise ValueError(f"Unknown pattern: {name!r}")
        if not bar or name != order[bar - 1]:
            sections.append({"name": name, "beat": bar * 4})
        for track, row in patterns[name].items():
            if track not in TRACKS or not isinstance(row, str) or len(row.split()) != STEPS:
                raise ValueError(f"{name}/{track}: expected a track with {STEPS} steps")
            events = channels[track]["samples" if track == "dmc" else "notes"]
            for step, cell in enumerate(row.split()):
                if cell == ".":
                    continue
                beat = bar * 4 + step / 4
                if cell == "-":
                    if events and events[-1]["beat"] + events[-1]["beats"] >= beat - 0.15:
                        events[-1]["beats"] = beat - events[-1]["beat"] + 0.25
                    continue
                value, patch, effect = unpack_cell(cell)
                if track in ("noise", "dmc") and (patch or effect not in EFFECTS[:3]):
                    raise ValueError(f"{track} cells support accent or short, not pitched patches")
                event: dict[str, Any] = {"beat": beat, "beats": 0.225}
                if track == "dmc":
                    if value not in DRUMS:
                        raise ValueError(f"Unknown kit sound: {value}")
                    event.update(sample_id=value, beats=0.25)
                elif track == "noise":
                    event.update(period=int(value), beats=0.2, decay=0.09, volume=0.85)
                else:
                    event["pitch"] = value
                    if patch:
                        event["instrument"] = patch
                    elif track != "triangle":
                        event["decay"] = 0.35
                    if effect == "slide":
                        event["slide_to"] = pitch_to_hz(value) * 2
                    elif effect == "vib":
                        event.update(vibrato_depth=0.45, vibrato_rate=8)
                    elif effect == "tie":
                        event.update(legato=True, beats=0.25)
                if effect == "short":
                    event["beats"] = 0.11
                elif effect == "accent":
                    event["volume"] = 1.15
                events.append(event)
    return {
        "channels": channels, "sections": sections, "duration": len(order) * 240 / tempo,
    }
