"""
Unified command-line interface for NESAUDIO.

Subcommands:
    nesaudio                         Launch the interactive Textual TUI
    nesaudio tui                     Launch the interactive Textual TUI
    nesaudio list [--dir PATH]       List available .nau songs
    nesaudio play <song> [--loop]    Play a .nau song in the terminal
    nesaudio render <song | --all>   Render .nau song(s) to 16-bit WAV
    nesaudio validate [files | --all] Validate .nau file syntax & fields
    nesaudio compare <song> <ref>    Compare a score to another score or WAV
"""

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import List, Optional

import numpy as np

from . import __version__
from .audio.engine import AudioEngine
from .audio.mixer import PROFILES
from .audio.render import render_file_to_wav
from .config import SAMPLE_RATE
from .music.library import list_songs, resolve_song_path
from .music.midi_import import import_midi_to_nau
from .music.native import NATIVE_EXTENSIONS, NativeTrack
from .music.parser import NAUParser, validate_nau_file
from .music.player import MusicPlayer


def configure_logging() -> None:
    """Send logs to a file so they never corrupt the terminal UI."""
    log_path = Path.home() / ".nesaudio.log"
    logging.basicConfig(
        filename=str(log_path),
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )


def cmd_tui() -> int:
    """Launch the interactive Textual TUI."""
    from .ui.app import NESAudioApp

    configure_logging()
    try:
        app = NESAudioApp()
        app.run()
        return 0
    except KeyboardInterrupt:
        print("\nExiting NESAUDIO...")
        return 0
    except Exception as exc:
        logging.getLogger(__name__).exception("Error starting NESAUDIO")
        print(f"Error starting NESAUDIO: {exc}", file=sys.stderr)
        return 1


def cmd_list(directory: Optional[str] = None) -> int:
    """List available .nau songs with metadata."""
    songs = list_songs(directory, include_native=True)
    if not songs:
        print("No .nau files found.")
        return 1

    parser = NAUParser()
    print(f"{'#':>2}  {'File':30s} {'Title':36s} {'BPM':>5s} {'Dur':>7s}")
    print("-" * 86)
    for idx, path in enumerate(songs, 1):
        try:
            if path.suffix.lower() in NATIVE_EXTENSIONS:
                native = NativeTrack(path, SAMPLE_RATE)
                print(f"{idx:2d}  {path.name:30s} {native.song.title[:36]:36s}  {native.count} tracks")
                native.close()
                continue
            song = parser.parse(str(path))
            print(
                f"{idx:2d}  {path.name:30s} {song.title[:36]:36s} "
                f"{song.tempo:>5} {song.duration:6.1f}s"
            )
        except Exception as exc:
            print(f"{idx:2d}  {path.name:30s} [INVALID: {exc}]")
    return 0


def cmd_play(song_ref: str, loop: bool = False,
             directory: Optional[str] = None, *, track: int = 1, profile: str = "classic") -> int:
    """Play a .nau song through the live audio engine."""
    try:
        filepath = resolve_song_path(song_ref, directory)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print("\nNESAUDIO Music Player")
    print("=" * 50)
    print(f"Loading: {filepath.name}")

    engine = AudioEngine()
    player = MusicPlayer(engine)

    try:
        engine.set_profile(profile)
        player.load(str(filepath), track=track)
        engine.start()

        info = player.get_song_info()
        print(f"Title:    {info['title']}")
        print(f"Composer: {info['composer']}")
        if player.native:
            print(f"Track:    {track}/{player.native.count}")
        else:
            print(f"Tempo:    {info['tempo']} BPM ({info['region'].upper()})")
        print(f"Duration: {info['duration']:.1f}s" + (" [LOOP]" if loop else ""))
        print("\nPlaying... (Press Ctrl+C to stop)\n")

        player.play(loop=loop)
        duration = player.get_duration()

        while player.is_playing():
            current = player.get_current_time()
            progress = player.get_progress()
            bar_length = 40
            filled = int(bar_length * progress)
            bar = "#" * filled + "-" * (bar_length - filled)
            print(f"\r[{bar}] {current:.1f}s / {duration:.1f}s", end="", flush=True)
            time.sleep(0.033)

        print("\n\n[OK] Playback finished!")
        return 0
    except KeyboardInterrupt:
        print("\n\n[STOP] Playback stopped by user")
        return 0
    except Exception as exc:
        print(f"\n[ERROR] {exc}", file=sys.stderr)
        return 1
    finally:
        player.stop()
        engine.stop()


def cmd_render(song_ref: Optional[str], out_path: Optional[str] = None,
               render_all: bool = False, sample_rate: int = SAMPLE_RATE,
               directory: Optional[str] = None, *, profile: str = "classic",
               stems: bool = False, track: int = 1, max_seconds: float = 900.0) -> int:
    """Render one or all .nau songs to WAV files deterministically."""
    if not 8000 <= sample_rate <= 384000 or not np.isfinite(max_seconds) or max_seconds <= 0:
        print("Expected 8000..384000 Hz and a positive duration", file=sys.stderr)
        return 2
    if render_all:
        songs = list_songs(directory)
        if not songs:
            print("No .nau files found.", file=sys.stderr)
            return 1
        out_dir = Path(out_path) if out_path else Path("recordings")
        failures = 0
        for nau in songs:
            try:
                dest = out_dir / (nau.stem + ".wav")
                _, audio = render_file_to_wav(
                    str(nau), str(dest), sample_rate, profile=profile, stems=stems,
                    max_seconds=max_seconds,
                )
                peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
                print(f"OK   {nau.name:34s} {len(audio) / sample_rate:6.2f}s  peak={peak:.3f}")
            except Exception as exc:
                failures += 1
                print(f"FAIL {nau.name:34s} {exc}", file=sys.stderr)
        return 1 if failures else 0

    if not song_ref:
        print("Error: specify a .nau file or --all", file=sys.stderr)
        return 2

    try:
        filepath = resolve_song_path(song_ref, directory)
        saved, audio = render_file_to_wav(
            str(filepath), out_path, sample_rate, profile=profile, track=track, stems=stems,
            max_seconds=max_seconds,
        )
    except (OSError, ValueError, TypeError, RuntimeError, OverflowError) as exc:
        print(f"FAIL {song_ref}: {exc}", file=sys.stderr)
        return 1

    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    print(f"Rendered {len(audio)} samples ({len(audio) / sample_rate:.2f}s) -> {saved}")
    print(f"Peak level: {peak:.3f}")
    if stems:
        print(f"Stems: {Path(saved).with_name(Path(saved).stem + '_stems')}")
    return 0


def cmd_validate(files: List[str], validate_all: bool = False,
                 directory: Optional[str] = None) -> int:
    """Validate one or more .nau files."""
    targets: List[Path] = []
    if validate_all or not files:
        targets = list_songs(directory)
        if not targets:
            print("No .nau files found.", file=sys.stderr)
            return 1
    else:
        for ref in files:
            try:
                targets.append(resolve_song_path(ref, directory))
            except FileNotFoundError as exc:
                print(f"FAIL {ref}: {exc}", file=sys.stderr)
                return 1

    failures = 0
    for path in targets:
        ok, err = validate_nau_file(str(path))
        if ok:
            print(f"OK   {path.name}")
        else:
            failures += 1
            print(f"FAIL {path.name}: {err}", file=sys.stderr)
    return 1 if failures else 0


def cmd_import(midi_file: str, out_path: Optional[str] = None,
               title: Optional[str] = None) -> int:
    """Import a Standard MIDI File (.mid) into a .nau song."""
    try:
        dest = import_midi_to_nau(midi_file, out_path=out_path, title=title)
        print(f"Imported MIDI -> {dest}")
        return 0
    except Exception as exc:
        print(f"FAIL {midi_file}: {exc}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nesaudio",
        description="NES-style terminal audio synthesizer, player, and renderer.",
    )
    parser.add_argument(
        "--version", action="version", version=f"nesaudio {__version__}"
    )

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("tui", help="Launch the interactive terminal synthesizer UI (default)")

    p_list = sub.add_parser("list", help="List available .nau, NSF and NSFe music files")
    p_list.add_argument("--dir", dest="directory", help="Additional music directory to scan")

    p_play = sub.add_parser("play", help="Play a score or NSF/NSFe track")
    p_play.add_argument("song", help="Path, filename, or song name")
    p_play.add_argument("--loop", action="store_true", help="Loop playback continuously")
    p_play.add_argument("--dir", dest="directory", help="Additional music directory to scan")

    p_render = sub.add_parser("render", help="Render a song or all .nau files to WAV")
    p_render.add_argument("song", nargs="?", help="Path, filename, or song name")
    p_render.add_argument("-o", "--output", dest="output", help="Output WAV path (or dir with --all)")
    p_render.add_argument("--all", dest="render_all", action="store_true", help="Render all songs")
    p_render.add_argument("--sample-rate", type=int, default=SAMPLE_RATE, help="Output sample rate")
    p_render.add_argument("--dir", dest="directory", help="Additional music directory to scan")
    p_render.add_argument("--stems", action="store_true", help="Also export five isolated .nau channels")
    p_render.add_argument("--seconds", type=float, default=900.0, help="Maximum render length")
    for command in (p_play, p_render):
        command.add_argument("--profile", choices=PROFILES, default="classic")
        command.add_argument("--track", type=int, default=1, help="NSF/NSFe subtrack (1-based)")

    p_compare = sub.add_parser("compare", help="Compare a song with a .nau or WAV reference")
    p_compare.add_argument("song")
    p_compare.add_argument("reference")

    p_val = sub.add_parser("validate", help="Validate .nau file(s)")
    p_val.add_argument("files", nargs="*", help="Paths or song names to validate")
    p_val.add_argument("--all", dest="validate_all", action="store_true", help="Validate all songs")
    p_val.add_argument("--dir", dest="directory", help="Additional music directory to scan")

    p_imp = sub.add_parser("import", help="Convert a Standard MIDI (.mid) file into .nau format")
    p_imp.add_argument("midi", help="Path to input .mid file")
    p_imp.add_argument("-o", "--output", dest="output", help="Output .nau file path")
    p_imp.add_argument("--title", dest="title", help="Override song title")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command in (None, "tui"):
        return cmd_tui()
    if args.command == "list":
        return cmd_list(directory=args.directory)
    if args.command == "play":
        return cmd_play(args.song, loop=args.loop, directory=args.directory,
                        track=args.track, profile=args.profile)
    if args.command == "render":
        return cmd_render(
            args.song,
            out_path=args.output,
            render_all=args.render_all,
            sample_rate=args.sample_rate,
            directory=args.directory,
            profile=args.profile, stems=args.stems, track=args.track, max_seconds=args.seconds,
        )
    if args.command == "compare":
        from .music.compare import compare_files

        try:
            print(compare_files(resolve_song_path(args.song), resolve_song_path(args.reference)))
            return 0
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            print(f"FAIL {args.song}: {exc}", file=sys.stderr)
            return 1
    if args.command == "validate":
        return cmd_validate(
            args.files, validate_all=args.validate_all, directory=args.directory
        )
    if args.command == "import":
        return cmd_import(args.midi, out_path=args.output, title=args.title)

    parser.print_help()
    return 2
