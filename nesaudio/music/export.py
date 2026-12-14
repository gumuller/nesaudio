"""Write user music without replacing an existing score on failure."""

import base64
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from .instruments import PRESETS
from .parser import NAUParser, SampleDefinition, Song


def new_song_path(directory: Path, prefix: str) -> Path:
    return directory / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}.nau"


def write_nau(dest: Path, data: dict | str) -> Path:
    text = data if isinstance(data, str) else yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=dest.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_text(text, encoding="utf-8")
        NAUParser().parse(str(temp))
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)
    return dest


def score_data(song: Song) -> dict:
    """Flatten an edited arrangement into ordinary, individually editable notes."""
    channels = {}
    for name, channel in song.channels.items():
        data: dict = {"enabled": channel.enabled, "volume": channel.volume}
        if name == "dmc":
            data["samples"] = [asdict(event) for event in channel.dmc_samples]
        elif name == "noise":
            data.update(mode=channel.mode, notes=[asdict(hit) for hit in channel.noise_notes])
        else:
            notes = []
            for note in channel.notes:
                row = asdict(note)
                del row["frequency"], row["slide_frequency"]
                notes.append({k: v for k, v in row.items() if v is not None and v != ""})
            data.update(duty_cycle=channel.duty_cycle, notes=notes)
        channels[name] = data
    samples = {}
    for key, sample in song.samples.items():
        if isinstance(sample, SampleDefinition) and sample.dpcm_bytes is not None:
            samples[key] = {
                "dpcm": base64.b64encode(sample.dpcm_bytes).decode("ascii"),
                "rate_index": sample.rate_index, "initial_level": sample.initial_level,
            }
        else:
            samples[key] = sample
    return {
        "title": song.title, "composer": song.composer, "genre": song.genre,
        "tempo": song.tempo, "time_signature": song.time_signature, "region": song.region,
        "duration": max(song.duration, song.compute_duration()), "loop_start": song.loop_start,
        "sections": [{"time": t, "name": label} for t, label in song.sections],
        "instruments": {k: v.to_dict() for k, v in song.instruments.items() if PRESETS.get(k) != v},
        "samples": samples, "channels": channels,
    }
