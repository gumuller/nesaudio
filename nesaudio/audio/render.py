"""
Deterministic offline rendering of .nau songs.

Renders a song through the *exact* same channel/scheduler/mixer path the live
engine uses, but without a sound device.  Because it is driven purely by the
sample clock it is fully reproducible, which makes it ideal for validation,
regression testing and exporting WAVs for A/B comparison against references.
"""

from pathlib import Path
from typing import Optional

import numpy as np

from .engine import AudioEngine
from .wav_io import write_wav
from ..music.player import MusicPlayer
from ..music.tracker import TRACKS
from ..config import SAMPLE_RATE, BUFFER_SIZE


def render_file(filepath: str, sample_rate: int = SAMPLE_RATE,
                block: int = BUFFER_SIZE, max_seconds: float = 900.0, *,
                profile: str = "classic", track: int = 1, solo: str | None = None) -> np.ndarray:
    """Render a score or native subtrack to mono or Studio stereo float32."""
    engine = AudioEngine(sample_rate, block)
    engine.set_profile(profile)
    player = MusicPlayer(engine)
    player.load(str(filepath), track=track)
    if solo:
        if solo not in TRACKS or player.native:
            raise ValueError("Stems require a .nau score and a valid channel")
        engine.toggle_solo(solo)
    engine.play_song(loop=False)

    blocks = []
    max_samples = min(round(max_seconds * sample_rate), engine.scheduler.total_samples)
    total = 0
    while engine.scheduler.playing and total < max_samples:
        chunk = engine._render_song_block(min(block, max_samples - total))
        blocks.append(chunk)
        total += len(chunk)

    if not blocks:
        return np.zeros((0, 2) if profile == "studio" else (0,), dtype=np.float32)
    return np.concatenate(blocks)


def render_file_to_wav(filepath: str, out_path: Optional[str] = None,
                       sample_rate: int = SAMPLE_RATE, *, profile: str = "classic",
                       track: int = 1, stems: bool = False,
                       max_seconds: float = 900.0) -> tuple[str, np.ndarray]:
    """Render a .nau file and write it to a WAV, returning (path, audio)."""
    if stems and Path(filepath).suffix.lower() != ".nau":
        raise ValueError("Stem export is available for .nau scores only")
    audio = render_file(filepath, sample_rate, profile=profile, track=track, max_seconds=max_seconds)
    if out_path is None:
        out_dir = Path("recordings")
        out_dir.mkdir(exist_ok=True)
        suffix = f"-{track}" if track != 1 else ""
        out_path = str(out_dir / (Path(filepath).stem + suffix + ".wav"))
    if Path(out_path).resolve() == Path(filepath).resolve():
        raise ValueError("Input and output must be different files")
    saved = write_wav(out_path, audio, sample_rate)
    if stems:
        dest = Path(saved)
        folder = dest.parent / (dest.stem + "_stems")
        for name in TRACKS:
            stem = render_file(filepath, sample_rate, profile=profile, solo=name, max_seconds=max_seconds)
            write_wav(folder / f"{name}.wav", stem, sample_rate)
    return saved, audio


if __name__ == "__main__":
    import sys

    from ..cli import main

    args = sys.argv[1:]
    if len(args) == 2 and not any(arg.startswith("-") for arg in args):
        args.insert(1, "-o")
    raise SystemExit(main(["render", *args]))
