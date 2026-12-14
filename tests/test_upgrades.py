"""
Tests for new TUI & Engine upgrades:
- Oscilloscope ring buffer & rising-edge trigger
- Per-channel VU peak meters & Solo toggle
- Live playback speed, NTSC/PAL & authentic triangle toggles
- 3-voice polyphony & 60 Hz chiptune arpeggiator
- Pure-Python MIDI (.mid) -> .nau importer & CLI
- Themes, Visualizers (Spectrum/Oscilloscope/PianoRoll/Split), HelpScreen, StepSequencerScreen
"""

import asyncio
import struct

import numpy as np

from nesaudio.audio.engine import AudioEngine
from nesaudio.cli import main as cli_main
from nesaudio.music.midi_import import import_midi_to_nau
from nesaudio.music.parser import NAUParser
from nesaudio.music.player import MusicPlayer
from nesaudio.ui.app import NESAudioApp
from nesaudio.ui.screens.help_screen import HelpScreen
from nesaudio.ui.screens.sequencer_screen import StepSequencerScreen


def _build_test_midi_bytes() -> bytes:
    """Build a minimal valid SMF Format 1 MIDI file with melody, bass, and drums."""
    def vlq(v: int) -> bytes:
        out = [v & 0x7F]
        v >>= 7
        while v:
            out.append((v & 0x7F) | 0x80)
            v >>= 7
        return bytes(reversed(out))

    def track_chunk(events: bytes) -> bytes:
        body = events + b"\x00\xFF\x2F\x00"
        return b"MTrk" + struct.pack(">I", len(body)) + body

    # Track 0: tempo 120 BPM + track name + melody on ch 0 (C5, E5, G5)
    t0 = bytearray()
    t0 += b"\x00\xFF\x03\x09Test Tune"
    t0 += b"\x00\xFF\x51\x03\x07\xA1\x20"  # 500,000 us = 120 BPM
    for note in (72, 76, 79):
        t0 += vlq(0) + bytes([0x90, note, 100])
        t0 += vlq(480) + bytes([0x80, note, 0])

    # Track 1: bass on ch 1 (C3, G2) + GM percussion on ch 9 (kick 36, snare 38)
    t1 = bytearray()
    for note in (48, 43):
        t1 += vlq(0) + bytes([0x91, note, 90])
        t1 += vlq(480) + bytes([0x81, note, 0])
    t1 += vlq(0) + bytes([0x99, 36, 110])
    t1 += vlq(240) + bytes([0x89, 36, 0])
    t1 += vlq(0) + bytes([0x99, 38, 100])
    t1 += vlq(240) + bytes([0x89, 38, 0])

    header = b"MThd" + struct.pack(">IHHH", 6, 1, 2, 480)
    return header + track_chunk(bytes(t0)) + track_chunk(bytes(t1))


def test_engine_oscilloscope_vu_solo_and_arp():
    engine = AudioEngine(44100, 512)
    out = np.zeros((512, 1), dtype=np.float32)

    # Play pulse1 and verify VU meter + oscilloscope waveform buffer
    engine.note_on("pulse1", 440.0)
    for _ in range(4):
        engine._audio_callback(out, 512, None, None)

    states = engine.get_channel_states()
    assert states["pulse1"]["level_meter"] > 0.2
    assert states["pulse2"]["level_meter"] == 0.0

    wave = engine.get_waveform_data(256)
    assert wave.shape == (256,)
    assert float(np.max(np.abs(wave))) > 0.05

    # Solo pulse2 -> mutes pulse1; unsolo restores pulse1
    assert engine.toggle_solo("pulse2") == "pulse2"
    assert not engine.channels.pulse1.enabled
    assert engine.channels.pulse2.enabled
    assert engine.toggle_solo("pulse2") is None
    assert engine.channels.pulse1.enabled

    # 60 Hz chiptune arpeggiator cycles through chord frequencies inside audio callback
    engine.set_arp_notes("pulse1", [261.63, 329.63, 392.00])
    seen_freqs = set()
    for _ in range(8):
        engine._render_freeplay_block(512)
        seen_freqs.add(round(engine.channels.pulse1.frequency, 1))
    assert len(seen_freqs) >= 2
    engine.set_arp_notes("pulse1", [])


def test_live_playback_speed_and_seek(tmp_path):
    nau = tmp_path / "spd.nau"
    nau.write_text(
        "title: spd\n"
        "tempo: 120\n"
        "channels:\n"
        "  pulse1:\n"
        "    notes:\n"
        "      - {time: 0.0, pitch: A4, duration: 4.0}\n",
        encoding="utf-8",
    )
    engine = AudioEngine(44100, 512)
    player = MusicPlayer(engine)
    player.load(str(nau))
    base_total = engine.scheduler.total_samples

    assert player.set_speed(2.0) == 2.0
    assert abs(engine.scheduler.total_samples - base_total // 2) <= 2

    player.seek(2.0)
    assert abs(player.get_current_time() - 2.0) < 0.05


def test_midi_importer_and_cli(tmp_path, capsys):
    mid = tmp_path / "demo.mid"
    mid.write_bytes(_build_test_midi_bytes())

    nau_out = tmp_path / "demo.nau"
    saved = import_midi_to_nau(str(mid), out_path=str(nau_out))
    assert saved == str(nau_out) and nau_out.exists()

    song = NAUParser().parse(str(nau_out))
    assert song.title == "Test Tune"
    assert song.tempo == 120
    assert "pulse1" in song.channels
    assert "triangle" in song.channels
    assert "noise" in song.channels
    assert len(song.channels["pulse1"].notes) == 3
    assert len(song.channels["noise"].noise_notes) == 2

    # CLI subcommand `nesaudio import`
    cli_out = tmp_path / "cli_import.nau"
    assert cli_main(["import", str(mid), "-o", str(cli_out)]) == 0
    assert "Imported MIDI" in capsys.readouterr().out
    assert cli_out.exists()


def test_import_effective_tempo_and_quoted_title(tmp_path, monkeypatch):
    mid = tmp_path / "slow.mid"
    mid.write_bytes(_build_test_midi_bytes().replace(b"\x07\xa1\x20", b"\x0f\x42\x40"))
    dest = tmp_path / "slow.nau"
    import_midi_to_nau(str(mid), title='The "Bridge"')
    song = NAUParser().parse(str(dest))
    assert song.title == 'The "Bridge"' and song.tempo == 60
    assert song.channels["pulse1"].notes[0].duration == 1
    original = dest.read_bytes()

    def reject(*args):
        raise ValueError("invalid output")

    monkeypatch.setattr(NAUParser, "parse", reject)
    assert cli_main(["import", str(mid), "--title", "Replacement"]) == 1
    assert dest.read_bytes() == original


def test_tui_visualizers_themes_poly_arp_and_modals(tmp_path):
    async def _run():
        engine = AudioEngine(44100, 512)
        app = NESAudioApp(audio_engine=engine, start_audio=False)
        async with app.run_test(size=(120, 38)) as pilot:
            # Cycle all 4 visualizers via F8
            assert app.viz_mode == "spectrum"
            await pilot.press("f8")
            assert app.viz_mode == "oscilloscope"
            assert app.oscilloscope_widget.display and not app.spectrum_widget.display
            await pilot.press("f8")
            assert app.viz_mode == "piano_roll"
            assert app.piano_roll_widget.display
            await pilot.press("f8")
            assert app.viz_mode == "split"
            assert app.spectrum_widget.display and app.oscilloscope_widget.display

            # Cycle all 3 retro themes via F7
            assert app.theme_name == "nes"
            await pilot.press("f7")
            assert app.theme_name == "famicom"
            await pilot.press("f7")
            assert app.theme_name == "dmg"
            await pilot.press("f7")
            assert app.theme_name == "nes"

            # 3-voice Polyphony mode (V -> poly) allocates pulse1, pulse2, triangle
            await pilot.press("v")
            assert app.poly_mode == "poly"
            await pilot.press("a")
            await pilot.press("d")
            await pilot.press("g")
            assert engine.channels.pulse1.active
            assert engine.channels.pulse2.active
            assert engine.channels.triangle.active

            # 60 Hz Arpeggiator mode (V -> arp)
            await pilot.press("v")
            assert app.poly_mode == "arp"
            await pilot.press("a")
            await pilot.press("d")
            assert len(engine._arp_frequencies) == 2

            # Solo (N), Region (F11), Authentic Triangle (F12), Speed (F9/F10)
            await pilot.press("n")
            assert engine.get_channel_states()["pulse1"]["solo"]
            await pilot.press("n")
            assert not engine.get_channel_states()["pulse1"]["solo"]

            await pilot.press("f11")
            assert engine.get_region() == "pal"
            await pilot.press("f12")
            assert engine.get_authentic_triangle() is True

            await pilot.press("f10")
            assert engine.get_playback_speed() == 1.25
            await pilot.press("f9")
            assert engine.get_playback_speed() == 1.0

            # Playlist next (.) and seek (right/left)
            await pilot.press("full_stop")
            assert app.music_player.current_song is not None
            await pilot.press("right")
            assert app.music_player.get_current_time() >= 4.5
            await pilot.press("left")
            assert app.music_player.get_current_time() < 1.0

            # Help modal (?)
            await pilot.press("question_mark")
            assert isinstance(app.screen, HelpScreen)
            await pilot.press("escape")
            assert not isinstance(app.screen, HelpScreen)

            # Step Sequencer modal (I) + export .nau to tmp_path
            await pilot.press("i")
            assert isinstance(app.screen, StepSequencerScreen)
            seq: StepSequencerScreen = app.screen
            seq.output_dir = tmp_path
            await pilot.press("space")  # toggle step
            await pilot.press("p")      # start live preview
            assert seq.previewing
            await pilot.press("s")      # export .nau and dismiss
            assert not isinstance(app.screen, StepSequencerScreen)
            exported = list(tmp_path.glob("pattern_*.nau"))
            assert len(exported) == 1
            parsed = NAUParser().parse(str(exported[0]))
            assert parsed.duration > 0

    asyncio.run(_run())
