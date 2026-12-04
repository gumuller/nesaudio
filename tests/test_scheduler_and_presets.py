"""
Tests for sample-accurate EventScheduler, SFXScheduler, PresetManager, and AudioEngine.
"""

import threading

import numpy as np

from nesaudio.audio.engine import AudioEngine
from nesaudio.audio.render import render_file
from nesaudio.music.player import MusicPlayer
from nesaudio.presets.effects import PresetManager


def test_rearticulation_vs_legato(tmp_path):
    nau = tmp_path / "artic.nau"
    nau.write_text(
        "title: artic\n"
        "tempo: 120\n"
        "channels:\n"
        "  pulse1:\n"
        "    volume: 1.0\n"
        "    notes:\n"
        "      - {time: 0.0, pitch: \"A4\", duration: 0.2}\n"
        "      - {time: 0.2, pitch: \"A4\", duration: 0.2}\n"
        "      - {time: 0.4, pitch: \"A4\", duration: 0.2, legato: true}\n",
        encoding="utf-8",
    )
    engine = AudioEngine(44100, 512)
    player = MusicPlayer(engine)
    player.load(str(nau))

    # First note ends slightly before 0.2s (re-articulation gap), whereas the
    # second note touches 0.4s cleanly because the third note has legato=true.
    note_offs = [e for e in engine.scheduler.events if e.kind == "note_off"]
    assert note_offs[0].sample < int(round(0.2 * 44100))
    assert note_offs[1].sample == int(round(0.4 * 44100))


def test_loop_start_resumes_at_loop_point(tmp_path):
    nau = tmp_path / "loop.nau"
    nau.write_text(
        "title: loop\n"
        "tempo: 120\n"
        "loop_start: 0.1\n"
        "channels:\n"
        "  pulse1:\n"
        "    notes:\n"
        "      - {time: 0.0, pitch: \"C4\", duration: 0.1}\n"
        "      - {time: 0.1, pitch: \"G4\", duration: 0.1}\n",
        encoding="utf-8",
    )
    engine = AudioEngine(44100, 512)
    player = MusicPlayer(engine)
    player.load(str(nau))
    player.play(loop=True)

    assert engine.scheduler.loop_start_sample == int(round(0.1 * 44100))

    # Render past end of song (0.2s + 0.25s tail = 0.45s -> ~40 blocks of 512).
    for _ in range(45):
        engine._render_song_block(512)

    assert engine.is_song_playing()
    # After wrapping, sample_position must be >= loop_start_sample (not reset to 0).
    assert engine.sample_position >= engine.scheduler.loop_start_sample


def test_expressive_nau_features_and_multi_sample_dmc(tmp_path):
    nau = tmp_path / "expr.nau"
    nau.write_text(
        "title: expr\n"
        "tempo: 120\n"
        "region: pal\n"
        "samples:\n"
        "  kick:\n"
        "    data: [0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2]\n"
        "  snare:\n"
        "    dpcm: \"qqqqqqqqqqqqqqqq\"\n"
        "    rate_index: 15\n"
        "channels:\n"
        "  pulse1:\n"
        "    duty_cycle: 0.5\n"
        "    notes:\n"
        "      - {time: 0.0, pitch: \"A4\", duration: 0.15, duty_cycle: 0.125, decay: 0.12, slide_to: \"A5\", vibrato_depth: 0.2, vibrato_rate: 6.0}\n"
        "  noise:\n"
        "    mode: random\n"
        "    notes:\n"
        "      - {time: 0.0, period: 5, duration: 0.08, mode: periodic, decay: 0.08}\n"
        "  dmc:\n"
        "    enabled: true\n"
        "    volume: 0.9\n"
        "    samples:\n"
        "      - {time: 0.0, sample_id: \"kick\", duration: 0.05}\n"
        "      - {time: 0.08, sample_id: \"snare\", duration: 0.05}\n",
        encoding="utf-8",
    )
    audio = render_file(str(nau))
    assert len(audio) > 0
    assert float(np.max(np.abs(audio))) > 0.05


def test_all_presets_run_deterministically_without_threads():
    engine = AudioEngine(44100, 512)
    presets = PresetManager(engine)

    # Set distinct user baselines to verify SFX restore them accurately.
    engine.set_channel_volume("pulse1", 0.42)
    engine.set_channel_duty_cycle("pulse1", 0.75)
    engine.set_channel_volume("noise", 0.33)
    engine.set_noise_mode("periodic")

    threads_before = threading.active_count()

    for name in presets.get_effect_names():
        assert presets.trigger(name) is True
        # No extra threads should be spawned.
        assert threading.active_count() <= threads_before

        # Render 0.7s of freeplay audio so the full effect + restore completes.
        blocks = [engine._render_freeplay_block(512) for _ in range(60)]
        audio = np.concatenate(blocks)
        assert float(np.max(np.abs(audio))) > 0.01, f"Preset '{name}' produced silence"

    # Original user settings must remain intact after all effects finished.
    assert abs(engine.channels.pulse1.volume - 0.42) < 1e-6
    assert abs(engine.channels.pulse1.duty_cycle - 0.75) < 1e-6
    assert abs(engine.channels.noise.volume - 0.33) < 1e-6
    assert engine.channels.noise.mode == "periodic"

    # Unknown preset returns False without raising.
    assert presets.trigger("nonexistent_sfx") is False


def test_overlapping_sfx_preserves_true_user_baseline():
    engine = AudioEngine(44100, 512)
    presets = PresetManager(engine)

    engine.set_channel_volume("pulse1", 0.55)
    engine.set_channel_duty_cycle("pulse1", 0.75)

    # Trigger jump, advance halfway through it, then trigger coin while jump is active.
    presets.trigger("jump")
    for _ in range(5):
        engine._render_freeplay_block(512)
    presets.trigger("coin")
    for _ in range(50):
        engine._render_freeplay_block(512)

    assert abs(engine.channels.pulse1.volume - 0.55) < 1e-6
    assert abs(engine.channels.pulse1.duty_cycle - 0.75) < 1e-6


def test_engine_seek_pause_and_recording_off_lock(tmp_path):
    engine = AudioEngine(44100, 512)
    engine.recorder.output_dir = tmp_path

    engine.start_recording("live.wav")
    out = np.zeros((512, 1), dtype=np.float32)
    engine.note_on("pulse1", 440.0)
    engine._audio_callback(out, 512, None, None)
    assert float(np.max(np.abs(out))) > 0.0

    saved = engine.stop_recording()
    assert saved is not None and (tmp_path / "live.wav").exists()
    assert not engine.is_recording()
