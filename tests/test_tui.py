"""
Headless Textual UI tests using Textual's Pilot harness (no sound device needed).
"""

import asyncio
from pathlib import Path

from nesaudio.audio.engine import AudioEngine
from nesaudio.music.parser import NAUParser
from nesaudio.ui.app import NESAudioApp
from nesaudio.ui.screens.note_editor import NoteEditor
from nesaudio.ui.screens.sequencer_screen import StepSequencerScreen
from nesaudio.ui.screens.song_browser import SongBrowserScreen


def test_tui_channel_switch_clears_notes_and_noise_is_playable():
    async def _run():
        engine = AudioEngine(44100, 512)
        app = NESAudioApp(audio_engine=engine, start_audio=False)
        async with app.run_test(size=(100, 32)) as pilot:
            # All 5 channel widgets mounted
            assert set(app.channel_widgets.keys()) == {
                "pulse1", "pulse2", "triangle", "noise", "dmc"
            }

            # Play C4 on pulse1
            await pilot.press("a")
            assert engine.channels.pulse1.active
            assert engine.channels.pulse1.frequency > 250.0

            # Switching to pulse2 must silence pulse1 (no stuck note)
            await pilot.press("2")
            assert app.current_channel == "pulse2"
            assert not engine.channels.pulse1._env.gate

            # Selecting Noise (4) and pressing keys must trigger noise periods 0..15
            await pilot.press("4")
            assert app.current_channel == "noise"
            await pilot.press("a")
            assert engine.channels.noise.active
            assert engine.channels.noise.period == 0

            await pilot.press("p")
            assert engine.channels.noise.period == 15

    asyncio.run(_run())


def test_tui_interactive_mixer_controls_and_sfx():
    async def _run():
        engine = AudioEngine(44100, 512)
        app = NESAudioApp(audio_engine=engine, start_audio=False)
        async with app.run_test(size=(100, 32)) as pilot:
            # Cycle duty cycle on pulse1 (default 0.5 -> 0.75)
            await pilot.press("c")
            assert engine.channels.pulse1.duty_cycle == 0.75

            # Mute & unmute pulse1
            await pilot.press("m")
            assert not engine.channels.pulse1.enabled
            await pilot.press("m")
            assert engine.channels.pulse1.enabled

            # Adjust channel volume & master volume
            vol_before = engine.channels.pulse1.volume
            await pilot.press("minus")
            assert engine.channels.pulse1.volume < vol_before

            mvol_before = engine.get_master_volume()
            await pilot.press("left_square_bracket")
            assert engine.get_master_volume() < mvol_before
            await pilot.press("right_square_bracket")
            assert abs(engine.get_master_volume() - mvol_before) < 1e-6

            # Noise mode toggle via 'c'
            await pilot.press("4")
            await pilot.press("c")
            assert engine.channels.noise.mode == "periodic"

            # Trigger sound effect via F1
            await pilot.press("f1")
            assert engine.sfx_scheduler.has_pending

            # Loop toggle via Tab
            assert not app.loop_song
            await pilot.press("tab")
            assert app.loop_song

    asyncio.run(_run())


def test_tui_song_browser_and_transport(tmp_path):
    nau = tmp_path / "demo.nau"
    nau.write_text(
        "title: Demo Track\n"
        "composer: Tester\n"
        "tempo: 120\n"
        "channels:\n"
        "  pulse1:\n"
        "    notes:\n"
        "      - {time: 0.0, pitch: C4, duration: 2.0}\n",
        encoding="utf-8",
    )

    async def _run():
        engine = AudioEngine(44100, 512)
        app = NESAudioApp(audio_engine=engine, start_audio=False)
        async with app.run_test(size=(100, 32)) as pilot:
            # Open song browser with 'b' and dismiss with Escape
            await pilot.press("b")
            assert isinstance(app.screen, SongBrowserScreen)
            await pilot.press("escape")
            assert not isinstance(app.screen, SongBrowserScreen)

            # Load song directly through callback and verify Play/Pause/Stop transport
            app._on_song_chosen(Path(nau))
            assert app.music_player.is_playing()
            assert not app.music_player.is_paused()

            await pilot.press("space")
            assert app.music_player.is_paused()

            await pilot.press("space")
            assert not app.music_player.is_paused()

            await pilot.press("0")
            assert not app.music_player.is_playing()

            # Escape quits the app cleanly
            await pilot.press("escape")

    asyncio.run(_run())


def test_compact_layout_takeover_and_preview_cancel(tmp_path):
    song = tmp_path / "held.nau"
    song.write_text("title: Held\nchannels: {pulse1: {notes: [{pitch: A4, duration: 10}]}}")

    async def run():
        engine = AudioEngine()
        app = NESAudioApp(audio_engine=engine, start_audio=False)
        async with app.run_test(size=(80, 24)) as pilot:
            app._on_song_chosen(song)
            engine._render_song_block(512)
            await pilot.press("2")
            engine._render_song_block(512)
            assert engine.get_channel_states()["pulse1"]["active"]
            for control in [*app.query("Button"), *app.channel_widgets.values(), app.keyboard_widget]:
                assert control.content_region.height >= 1
                assert control.region.right <= 80 and control.region.bottom <= 24
            await pilot.press("1", "enter", "a")
            assert engine.get_takeover() == "pulse1" and app.viz_mode == "piano_roll"
            assert abs(engine.get_channel_states()["pulse1"]["frequency"] - 262) < 2
            await pilot.press("enter", "ctrl+a", "right", "ctrl+b")
            assert engine.get_takeover() is None
            a, b = engine.get_practice_loop()
            assert abs(b - a - 5) < 1e-5
            await pilot.press("ctrl+l", "ctrl+f", "ctrl+r")
            assert app.focus_viz and app.crt
            await pilot.press("escape", "i", "right", "down", "left", "left")
            assert isinstance(app.screen, StepSequencerScreen)
            grid = app.screen.grid_widget
            assert (grid.cursor_row, grid.cursor_col) == (1, 15)
            await pilot.press("p", "escape", "space")
            engine._render_song_block(512)
            assert app.music_player.is_playing()
            assert app.music_player.current_song.title == "Held"
            assert abs(engine.get_channel_states()["pulse1"]["frequency"] - 440) < 2

    asyncio.run(run())


def test_tracker_roundtrip_links_and_instrument(tmp_path):
    async def run():
        engine = AudioEngine()
        app = NESAudioApp(audio_engine=engine, start_audio=False)
        async with app.run_test(size=(100, 32)) as pilot:
            await pilot.press("i", "c", "space", "tab", "e", "ctrl+r", "right", "space")
            seq = app.screen
            assert isinstance(seq, StepSequencerScreen)
            assert seq.order[0] == seq.order[1] and not app.loop_song
            await pilot.press("ctrl+d", "d", "right", "space", "enter", "l")
            assert seq.order[2] != seq.order[1]
            assert seq.cell.endswith(":custom")
            preview = seq.build_song()
            path = seq.export_to_file(tmp_path / "tracker.nau")
            saved = NAUParser().parse(str(path))
            assert saved == preview
            assert len(saved.channels["pulse1"].notes) == 6
            assert abs(saved.duration - 720 / seq.tempo) < 1e-6
            assert abs(saved.loop_start - 480 / seq.tempo) < 1e-6
            assert StepSequencerScreen(song=saved).build_song() == preview
            await pilot.press("escape")

    asyncio.run(run())


def test_favorites_playlist_audition_and_settings(tmp_path, monkeypatch):
    original, audition = tmp_path / "one.nau", tmp_path / "two.nau"
    original.write_text("title: One\nduration: 10\n")
    audition.write_text("title: Two\nduration: 12\n")
    monkeypatch.setattr("nesaudio.ui.app.list_songs", lambda **kwargs: [original, audition])
    settings = tmp_path / "prefs.json"

    async def run():
        app = NESAudioApp(start_audio=False, settings_path=settings)
        async with app.run_test(size=(80, 24)) as pilot:
            app._on_song_chosen(original)
            app.music_player.seek(3)
            await pilot.press("b", "n", "x", "enter", "down", "f", "a", "l", "space")
            assert app.screen.visible_songs == [audition]
            assert app.audio_engine.scheduler.song_samples == 12 * 44100
            await pilot.press("escape")
            assert app.music_player.current_song.title == "One"
            assert app.music_player.get_current_time() == 3 and app.music_player.is_playing()
            await pilot.press("f7", "ctrl+r", "ctrl+o", "tab", "tab", "right", "escape")
        reopened = NESAudioApp(start_audio=False, settings_path=settings)
        async with reopened.run_test(size=(80, 24)) as pilot:
            assert reopened.preferences.queue == [str(audition)]
            assert reopened.preferences.favorites == {str(audition)}
            assert reopened.crt and reopened.theme_name == "famicom"
            assert reopened.audio_engine.get_profile() == "studio"
            assert reopened.audio_engine.studio_controls()["pulse1"] == -0.5
            await pilot.press("b", "v", "enter")
            assert reopened.music_player.current_song.title == "Two"

    asyncio.run(run())


def test_roll_scrub_and_edit_copy(tmp_path):
    path = tmp_path / "original.nau"
    path.write_text("channels: {pulse1: {notes: [{pitch: A4, duration: 6}]}}")

    async def run():
        app = NESAudioApp(start_audio=False)
        async with app.run_test(size=(120, 38)) as pilot:
            app._on_song_chosen(path)
            await pilot.press("f8", "f8")
            await pilot.click(app.piano_roll_widget, offset=(16, 4))
            assert app.music_player.get_current_time() > 0
            await pilot.click(app.piano_roll_widget, offset=(16, 4), shift=True)
            assert isinstance(app.screen, NoteEditor)
            app.screen.output_dir = tmp_path
            await pilot.press("up", "enter")
            assert app.music_player.current_song.channels["pulse1"].notes[0].pitch == "A#4"
            assert NAUParser().parse(str(path)).channels["pulse1"].notes[0].pitch == "A4"

    asyncio.run(run())
