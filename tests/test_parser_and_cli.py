"""
Tests for NAUParser validation, music library discovery, and unified CLI subcommands.
"""

import subprocess
import sys
import wave

import pytest

from nesaudio.cli import main as cli_main
from nesaudio.music.library import list_songs, resolve_song_path
from nesaudio.music.parser import NAUParser, validate_nau_file


def test_all_bundled_songs_parse_cleanly():
    songs = list_songs()
    assert len(songs) >= 18
    parser = NAUParser()
    for path in songs:
        song = parser.parse(str(path))
        assert song.duration > 0
        assert song.tempo > 0
        assert song.channels


@pytest.mark.parametrize(
    "content",
    [
        "",
        "- just a list\n- not a dict\n",
        "title: bad_tempo\ntempo: 0\nchannels: {}\n",
        "title: neg_tempo\ntempo: -120\nchannels: {}\n",
        "title: bad_region\ntempo: 120\nregion: mars\nchannels: {}\n",
        "channels: {pulse1: {notes: [{pitch: A4, volume: .nan}]}}",
        "channels: {noise: {notes: [{period: 2, volume: .inf}]}}",
        "channels: {dmc: {samples: [{volume: -.inf}]}}",
        "title: bad_time\ntempo: 120\nchannels:\n  pulse1:\n    notes:\n      - {time: -1.0, pitch: C4, duration: 0.5}\n",
        "title: bad_period\ntempo: 120\nchannels:\n  noise:\n    notes:\n      - {time: 0.0, period: 99, duration: 0.1}\n",
        "title: bad_loop\ntempo: 120\nloop_start: 5.0\nchannels:\n  pulse1:\n    notes:\n      - {time: 0.0, pitch: C4, duration: 1.0}\n",
    ],
)
def test_parser_rejects_invalid_nau(tmp_path, content):
    bad = tmp_path / "bad.nau"
    bad.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        NAUParser().parse(str(bad))
    ok, err = validate_nau_file(str(bad))
    assert not ok and err


def test_parser_handles_null_notes_and_beat_loop_start(tmp_path):
    nau = tmp_path / "ok.nau"
    nau.write_text(
        "title: ok\n"
        "tempo: 120\n"
        "loop_start_beat: 2.0\n"
        "channels:\n"
        "  pulse1:\n"
        "    notes:\n"
        "      - {beat: 0.0, pitch: C4, beats: 4.0}\n"
        "  pulse2:\n"
        "    notes:\n",
        encoding="utf-8",
    )
    song = NAUParser().parse(str(nau))
    assert song.loop_start == pytest.approx(1.0)
    assert song.channels["pulse2"].notes == []


def test_cli_list_validate_and_render(tmp_path, capsys):
    assert cli_main(["list"]) == 0
    out = capsys.readouterr().out
    assert "mario_overworld.nau" in out

    assert cli_main(["validate", "--all"]) == 0
    out = capsys.readouterr().out
    assert "OK" in out

    # Resolve by stem
    resolved = resolve_song_path("mario_overworld")
    assert resolved.name == "mario_overworld.nau"

    # Render a small custom song via CLI
    mini = tmp_path / "mini.nau"
    mini.write_text(
        "title: mini\n"
        "tempo: 120\n"
        "channels:\n"
        "  pulse1:\n"
        "    notes:\n"
        "      - {time: 0.0, pitch: A4, duration: 0.1}\n",
        encoding="utf-8",
    )
    wav_out = tmp_path / "mini.wav"
    assert cli_main(["render", str(mini), "-o", str(wav_out)]) == 0
    assert wav_out.exists()
    with wave.open(str(wav_out), "rb") as w:
        assert w.getnchannels() == 1
        assert w.getnframes() == 15435

    # Invalid file fails validation with non-zero exit code
    bad = tmp_path / "broken.nau"
    bad.write_text("tempo: -5\n", encoding="utf-8")
    assert cli_main(["validate", str(bad)]) == 1
    assert cli_main(["render", str(bad), "-o", str(wav_out)]) == 1
    assert "broken.nau" in capsys.readouterr().err


def test_cli_renders_without_loading_audio_backend(tmp_path):
    wav_out = tmp_path / "offline.wav"
    # Run in a fresh interpreter so an earlier import cannot hide a dependency.
    script = (
        "import runpy, sys; "
        "sys.modules['sounddevice'] = None; "
        "sys.argv[0] = 'nesaudio'; "
        "runpy.run_module('nesaudio', run_name='__main__')"
    )
    song = resolve_song_path("mario_overworld")
    subprocess.run(
        [sys.executable, "-c", script, "render", str(song), "-o", str(wav_out)],
        check=True,
        timeout=30,
    )
    with wave.open(str(wav_out), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getnframes() > 0
