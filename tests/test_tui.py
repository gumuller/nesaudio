"""
Headless Textual UI tests using Textual's Pilot harness (no sound device needed).
"""

import asyncio
from pathlib import Path

from nesaudio.audio.engine import AudioEngine
from nesaudio.ui.app import NESAudioApp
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
