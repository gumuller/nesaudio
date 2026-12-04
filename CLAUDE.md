# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

NESAUDIO is a Python-based terminal application providing authentic Nintendo Entertainment System (2A03/2A07 APU) audio synthesis, playback, offline WAV rendering, and a Textual-based TUI. Music files use the `.nau` format (YAML-based).

## Development Commands

### Running the Application
```bash
# Launch interactive TUI
python -m nesaudio
nesaudio

# CLI subcommands
nesaudio list
nesaudio play mario_overworld [--loop]
nesaudio render mario_overworld -o mario.wav
nesaudio render --all
nesaudio validate --all
```

### Installation
```bash
pip install -e ".[dev]"
```

### Testing & Linting
```bash
# Run full test suite
python -m pytest -q

# Lint and type check
ruff check nesaudio tests
mypy nesaudio
```

## Architecture

### Core Audio System (`nesaudio/audio/`)

The audio engine runs sample-accurately inside the sounddevice callback thread:

1. **APU Hardware Constants (`apu.py`)**: NTSC & PAL CPU clocks, 11-bit timer quantization, noise/DMC period tables, 32-step triangle staircase, PolyBLEP residual, 1-bit DPCM decoder, and Blargg's non-linear mixer formula.
2. **Waveforms (`waveforms.py`)**: Sample-exact block generators (`generate_pulse_block`, `generate_triangle_block`, `generate_noise_block`) with normalized phase continuity.
3. **Channels (`channels.py`)**: `ChannelManager` coordinates 5 channels (`PulseChannel` x2, `TriangleChannel`, `NoiseChannel`, `DMCChannel`) outputting hardware DAC levels (`0..15`, DMC `0..127`) with de-click envelopes, 4-bit stepped `VolumeDecayEnvelope`, authentic `SweepUnit`, pitch slides/vibrato, sample-accurate noise length counter, and vectorized multi-sample DMC bank.
4. **Mixer (`mixer.py`)**: Blargg's non-linear mixer + NES analog filter chain (90 Hz HPF, 440 Hz HPF, 14 kHz LPF) + transparent soft-limiting above 0.85.
5. **Schedulers (`scheduler.py`)**: `EventScheduler` for sample-accurate `.nau` playback (with re-articulation gaps, per-note overrides, and `loop_start` support) and `SFXScheduler` for thread-free, race-free sound effects that restore pre-SFX user baselines.
6. **AudioEngine (`engine.py`)**: Thread-safe (`RLock`) coordinator driving sounddevice, live play, song playback, SFX, spectrum updates, and lock-free recording saves.
7. **SpectrumAnalyzer (`spectrum.py`)**: Precomputed Hann window + in-place ring shift + deduplicated logarithmic FFT bins.
8. **Recorder (`recorder.py`) & WAV I/O (`wav_io.py`) & Renderer (`render.py`)**: Shared clipped 16-bit PCM WAV writer; `render.py` runs deterministic offline rendering through the exact live engine path.

### Music System (`nesaudio/music/`)
- **`parser.py`**: Validates and parses `.nau` YAML files (seconds or beat grid, loop points, NTSC/PAL, per-note duty/decay/slide/vibrato/legato, PCM/DPCM samples).
- **`player.py`**: Thread-safe `MusicPlayer` loading songs, playback speed, seeking, and DMC sample banks into `AudioEngine`.
- **`library.py`**: Discovers `.nau` files from local `music/`, repo checkout, or bundled wheel data (`nesaudio._bundled_music`).
- **`midi_import.py`**: Pure-Python Standard MIDI (`.mid`) → `.nau` importer exposed via `nesaudio import`.
- **`pitch.py`**: Scientific pitch notation <-> Hz conversions.

### UI System (`nesaudio/ui/`)
- **`app.py`**: `NESAudioApp` Textual TUI with live piano + Noise period playing, 3-voice Polyphony / 60 Hz Chiptune Arpeggiator (`V`), interactive mixer controls (volume, mute, solo, duty/mode, master volume, NTSC/PAL, authentic triangle), playlist & seekable speed-adjustable transport, 4 visualizer modes (`F8`), 3 switchable retro themes (`F7`), and injectable `AudioEngine` for headless testing.
- **`themes.py`**: Switchable retro skins (`Classic NES`, `Famicom Gold`, `Game Boy DMG`).
- **`screens/`**: `SongBrowserScreen` (`B`), `StepSequencerScreen` (`I`, 16-step pattern composer + `.nau` exporter), and `HelpScreen` (`?`).
- **`widgets/`**: `SpectrumWidget`, `OscilloscopeWidget` (Unicode Braille 2×4 canvas), `PianoRollWidget` (scrolling song/live note roll), `ChannelControlWidget` (clickable cards with live VU peak meters & Solo/Mute badges), `KeyboardWidget` (auto-lit playback keys), and `SFXPadWidget` (mouse-clickable transport & SFX pads).

### Presets & CLI
- **`presets/effects.py`**: 6 preset sound effects scheduled via `SFXStep` into `AudioEngine.trigger_sfx()` (no `time.sleep` threads).
- **`cli.py` / `__main__.py`**: Unified `argparse` CLI (`tui`, `list`, `play`, `render`, `validate`). Packaging and tool config live in `pyproject.toml`.

## Key Invariants
- Always mutate channel state through `AudioEngine`'s locked methods (`note_on`, `noise_on`, `note_off`, `set_channel_*`, `trigger_sfx`) rather than reaching past `audio_engine.lock`.
- Never perform disk I/O while holding `audio_engine.lock` (`stop_recording()` detaches buffers under lock and writes outside).
- Keep waveform outputs `float32` and exact requested sample count.
- 20 sample `.nau` tracks are bundled in `music/` and packaged as `nesaudio._bundled_music`.
