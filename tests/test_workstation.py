"""Playback paths shared by the terminal workstation and offline renderer."""

import struct
import wave

import numpy as np
import pytest

from nesaudio.audio.engine import AudioEngine
from nesaudio.audio.render import render_file
from nesaudio.cli import main
from nesaudio.music.native import _library
from nesaudio.music.parser import ChannelData, NAUParser, Note, Song
from nesaudio.music.player import MusicPlayer


def test_takeover_survives_loop_and_returns_to_held_note():
    engine = AudioEngine()
    engine.load_song(Song(channels={
        "pulse1": ChannelData(notes=[Note(0, "A4", 1), Note(1, "C5", 1)]),
        "pulse2": ChannelData(notes=[Note(0, "C4", 2)]),
    }))
    engine.play_song()
    engine.set_playback_speed(2)
    engine.seek_song(0.5)
    assert np.ptp(engine._render_song_block(512)) > 0
    assert engine.get_channel_states()["pulse1"]["frequency"] == pytest.approx(440, abs=2)
    engine.set_takeover("pulse1")
    engine.note_on("pulse1", 880)
    engine.set_practice_loop(0.8, 1.2)
    engine._render_song_block(11025)
    assert engine.get_song_time() == pytest.approx(0.9)
    assert engine.get_channel_states()["pulse1"]["frequency"] == pytest.approx(880, abs=4)
    assert engine.get_channel_states()["pulse2"]["active"]
    engine._render_song_block(3500)
    engine.set_takeover(None)
    assert engine.get_channel_states()["pulse1"]["frequency"] == pytest.approx(523, abs=3)
    engine.set_practice_loop()
    engine.seek_song(2)
    engine._render_song_block(8192)
    assert not engine.is_song_playing()
    assert not np.any(engine._render_freeplay_block(512))


@pytest.mark.parametrize("duration", [0.0, 0.8])
def test_short_score_cannot_leave_a_stuck_voice(duration):
    engine = AudioEngine()
    engine.load_song(Song(duration=0.1, channels={
        "pulse1": ChannelData(notes=[Note(0, "A4", duration)]),
    }))
    engine.play_song()
    engine._render_song_block(16000)
    assert not engine.is_song_playing()
    assert not np.any(engine._render_freeplay_block(512))


def test_instrument_frames_and_delayed_vibrato():
    song = NAUParser().parse_data({
        "instruments": {"bell": {"duty": [0.125, 0.5], "envelope": [15, 5],
                                 "vibrato_rate": 6, "vibrato_depth": 1, "vibrato_delay": 0.1}},
        "channels": {"pulse1": {"instrument": "bell", "notes": [{"pitch": "A4"}]}},
    })
    engine = AudioEngine()
    engine.load_song(song)
    engine.play_song()
    engine._render_song_block(735)
    first = engine.get_channel_states()["pulse1"]
    assert first["duty_cycle"] == 0.125
    peak = engine.get_channel_waveforms()["pulse1"].max()
    engine._render_song_block(735)
    second = engine.get_channel_states()["pulse1"]
    assert second["duty_cycle"] == 0.5 and first["frequency"] == second["frequency"]
    assert 0 < engine.get_channel_waveforms()["pulse1"].max() < peak
    engine._render_song_block(4700)
    assert engine.get_channel_states()["pulse1"]["frequency"] != first["frequency"]


def test_profile_switch_and_stereo_recording(tmp_path):
    engine = AudioEngine()
    engine.recorder.output_dir = tmp_path
    output = np.zeros((512, 2), dtype=np.float32)
    engine.start_recording("performance.wav")
    engine.set_profile("authentic")
    engine.note_on("pulse1", 440)
    engine._audio_callback(output, len(output), None, None)
    assert np.ptp(output) > 0 and np.array_equal(output[:, 0], output[:, 1])
    engine.set_profile("studio")
    engine.set_studio_control("pulse1", -1)
    engine._audio_callback(output, len(output), None, None)
    assert np.ptp(output[:, 0]) > 0 and not np.any(output[:, 1])
    with wave.open(engine.stop_recording()) as recording:
        assert recording.getnchannels() == 2 and recording.getnframes() == 1024


def test_builtin_drum_kit_and_no_deferred_effects():
    from nesaudio.presets.effects import PresetManager

    engine = AudioEngine()
    drum_hits = []
    for drum in ("kick", "snare", "hat"):
        engine.dmc_on(drum)
        drum_hits.append(engine._render_freeplay_block(4096))
    assert all(np.ptp(block) > 0.01 for block in drum_hits)
    assert not np.array_equal(drum_hits[0], drum_hits[1])
    engine.load_song(Song(duration=0.01))
    engine.play_song()
    PresetManager(engine).trigger("jump")
    engine._render_song_block(engine.scheduler.total_samples)
    assert not np.any(engine._render_freeplay_block(1024))


def test_studio_render_stems_and_comparison(tmp_path, capsys):
    song = tmp_path / "tone.nau"
    song.write_text("channels: {pulse1: {notes: [{duration: 0.1, pitch: A4}]}}", encoding="utf-8")
    assert len(render_file(str(song), block=1024, max_seconds=0.01)) == 441
    mono = render_file(str(song), profile="authentic")
    assert mono.ndim == 1 and mono.dtype == np.float32
    mix = tmp_path / "mix.wav"
    assert main(["render", str(song), "--stems", "--profile", "studio", "-o", str(mix)]) == 0
    with wave.open(str(mix)) as wav:
        assert wav.getnchannels() == 2 and wav.getnframes() == len(mono)
        stereo = np.frombuffer(wav.readframes(len(mono)), dtype="<i2").reshape(-1, 2)
        assert not np.array_equal(stereo[:, 0], stereo[:, 1])
    folder = tmp_path / "mix_stems"
    assert len(list(folder.glob("*.wav"))) == 5
    with wave.open(str(folder / "triangle.wav")) as wav:
        assert not any(wav.readframes(len(mono)))
    assert main(["compare", str(song), str(song)]) == 0
    assert "1 paired, 0 extra, 0 missing" in capsys.readouterr().out
    assert main(["compare", str(song), str(mix)]) == 0
    assert "Envelope offset" in capsys.readouterr().out


@pytest.mark.parametrize("ext", ["nsf", "nsfe"])
def test_native_tracks_with_original_pulse_fixture(ext, tmp_path):
    try:
        _library()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    # A minimal NES music driver: enable pulse 1, set constant volume and timer, return.
    code = bytes.fromhex("a9 01 8d 15 40 a9 bf 8d 00 40 a9 fd 8d 02 40 a9 08 8d 03 40 60 60")

    def chunk(tag, data):
        return struct.pack("<I", len(data)) + tag + data

    if ext == "nsf":
        header = struct.pack("<5sBBBHHH", b"NESM\x1a", 1, 2, 1, 0x8000, 0x8000, 0x8015)
        raw = header.ljust(128, b"\0") + code
    else:
        info = struct.pack("<HHHBBBB", 0x8000, 0x8000, 0x8015, 0, 0, 2, 0)
        raw = b"NSFE" + chunk(b"INFO", info) + chunk(b"DATA", code) + chunk(b"NEND", b"")
    path = tmp_path / f"tone.{ext}"
    path.write_bytes(raw)
    audio = render_file(str(path), track=2, max_seconds=0.1)
    assert audio.shape == (4410,) and np.ptp(audio) > 0.01
    player = MusicPlayer(AudioEngine())
    with pytest.raises(ValueError, match="1..2"):
        player.load(str(path), track=3)
    player.load(str(path))
    player.play()
    player.seek(1)
    assert np.ptp(player.audio_engine._render_song_block(2048)) > 0
