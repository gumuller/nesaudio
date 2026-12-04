"""
Backwards-compatible wrapper for playing .nau files.

Prefer the unified CLI: ``nesaudio play <song> [--loop]`` or ``nesaudio list``.
"""

import sys

from nesaudio.cli import cmd_play
from nesaudio.music.library import list_songs


def play_nau_file(filepath: str, loop: bool = False) -> int:
    """Play a .nau music file."""
    return cmd_play(filepath, loop=loop)


def main() -> int:
    if len(sys.argv) > 1:
        return cmd_play(sys.argv[1])

    songs = list_songs()
    if not songs:
        print("No .nau files found in music/ directory")
        return 1

    print("\nNESAUDIO Music Player")
    print("=" * 50)
    print("\nAvailable songs:")
    for i, song in enumerate(songs, 1):
        print(f"  {i:2d}. {song.name}")

    print("\nTip: you can also run `nesaudio play <song>` or `nesaudio list`.")
    try:
        choice = input(f"\nEnter song number (1-{len(songs)}) or press Enter for #1: ").strip()
        idx = (int(choice) if choice else 1) - 1
        if 0 <= idx < len(songs):
            return cmd_play(str(songs[idx]))
        print("Invalid choice")
        return 1
    except (ValueError, KeyboardInterrupt):
        print("\nCancelled")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
