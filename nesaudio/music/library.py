"""
Discovery helpers for .nau music files across local and bundled locations.
"""

from importlib import resources
from pathlib import Path
from typing import List, Optional

from ..config import MUSIC_DIR


def find_music_dirs(extra_dir: Optional[str] = None) -> List[Path]:
    """Return existing directories that may contain .nau files, in priority order."""
    candidates: List[Path] = []
    if extra_dir:
        candidates.append(Path(extra_dir))

    candidates.append(Path.cwd() / MUSIC_DIR)

    # Repository-root music/ when running from an editable checkout elsewhere.
    repo_music = Path(__file__).resolve().parents[2] / MUSIC_DIR
    candidates.append(repo_music)

    # Bundled package data when installed from a wheel.
    try:
        bundled = resources.files("nesaudio").joinpath("_bundled_music")
        bundled_path = Path(str(bundled))
        candidates.append(bundled_path)
    except Exception:
        pass

    seen: set[Path] = set()
    existing: List[Path] = []
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            existing.append(resolved)
    return existing


def list_songs(directory: Optional[str] = None) -> List[Path]:
    """List unique .nau files sorted by filename across available music dirs."""
    by_name: dict[str, Path] = {}
    for music_dir in find_music_dirs(directory):
        for path in sorted(music_dir.glob("*.nau")):
            by_name.setdefault(path.name, path)
    return [by_name[name] for name in sorted(by_name)]


def resolve_song_path(ref: str, directory: Optional[str] = None) -> Path:
    """Resolve a path, filename, or stem (e.g. 'mario_overworld') to a .nau file."""
    direct = Path(ref)
    if direct.is_file():
        return direct

    candidate_names = [ref] if ref.endswith(".nau") else [ref, f"{ref}.nau"]
    for music_dir in find_music_dirs(directory):
        for name in candidate_names:
            cand = music_dir / name
            if cand.is_file():
                return cand

    raise FileNotFoundError(f"Music file not found: {ref}")
