# 🎮 NESAUDIO

**NES-style Terminal Audio Application**

A terminal music workstation with five NES-style voices. **Listen** to a score, **Perform** one of its parts on the keyboard, or **Compose** a new arrangement in the tracker. Live playback, recording and offline export use the same engine.

![Python](https://img.shields.io/badge/python-3.10+-blue.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

## ✨ Features

### 🎹 Live Sound Generation & Interactive Mixer
- **Keyboard Control**: Play notes in real-time using your QWERTY keyboard across all 5 NES channels (including all 16 Noise periods)
- **5 Authentic NES Channels**:
  - 2 Pulse Wave channels (band-limited PolyBLEP square waves, 4 duty cycles, hardware 2A03 sweep unit, stepped 4-bit volume decay, pitch slides & vibrato)
  - 1 Triangle Wave channel (16-level / 32-step staircase, optional fixed-volume hardware mode)
  - 1 Noise channel (15-bit LFSR in random/periodic modes, authentic NTSC/PAL period tables, sample-accurate length counter & decay)
  - 1 DMC channel (multi-sample bank + 1-bit DPCM decoding)
- **Non-Linear APU Mixer & Filters**: Blargg's non-linear channel mixing, 90 Hz + 440 Hz high-pass and 14 kHz low-pass analog filters, and transparent soft-limiting
- **Interactive TUI Mixer**: Adjust per-channel volume, mute, solo, pulse duty cycle, noise mode and master volume live. `Ctrl+O` opens the profile and stereo mixer.
- **Play along**: Select a `.nau` voice with `1`–`5` and press `Enter` to take it over. The other parts keep playing and the piano roll shows the written part. Press `Enter` again to hand it back. `Ctrl+A` and `Ctrl+B` set a practice loop; `Ctrl+L` clears it.
- **Sound design**: `Ctrl+D` edits stepped duty, volume, decay and delayed vibrato with a waveform preview. Channel 5 has six synthesized DPCM drums: kick, snare, hat, tom, clap and zap.

### 🎵 Music Playback & Offline Rendering
- **Custom `.nau` Format**: Human-readable YAML music format supporting both second-based and tempo beat-grid timing, loop points, NTSC/PAL clocks, per-note duty/decay/slides/vibrato, and DMC samples
- **Cartridge shelf**: `B` opens the collection. Preview with `Space`, star with `F`, show favorites with `V`, cycle categories with `C`, or show all with `B`. `N` names a playlist, `A` adds or removes a song and `L` cycles playlists. `Enter` on a playlist plays from that song through the end, unless looping.
- **34 bundled tracks**: Classical and folk arrangements, short sketches, chiptune excerpts, and original metal tracks. Nine extended editions add multi-section arrangements, intro-skipping loops and playable fifth-channel percussion. Try `dragon_slayer_extended` or `night_stalker_extended`.
- **Skywire**: Five original tracker songs, from power metal and synthwave through ragtime and ambient music. Start at **Skywire 01 / Sunforge Riders** in the shelf and use `.` to advance. The opening horn call returns in a major key in **05 / Break the Sky**.
- **Offline export**: Render 16-bit WAV, optionally with five isolated `.nau` voice files alongside the main mix. The hardware mixer is nonlinear, so adding the isolated stems is not equivalent to the full mix.
- **Native driver playback**: Optional [Game Music Emu](https://github.com/libgme/game-music-emu) support for your own `.nsf` and `.nsfe` files, including subtracks.

### 🎨 Real-time Visualization, Sequencer & Themes
- **4 Visualizer Modes (`F8`)**: Logarithmic **Spectrum Analyzer**, high-res **Unicode Braille Oscilloscope** (`2×4` sub-pixel dots with rising-edge trigger), scrolling **Live Piano Roll**, and **Split View** (Spectrum + Oscilloscope)
- **Performance display**: Per-voice waveforms, peak meters, active notes, beat and drum indicators, a clickable timeline, and section navigation on wide screens. `Ctrl+F` focuses the visualizer and `Ctrl+R` toggles scanlines.
- **3 Switchable Retro Themes (`F7`)**: Classic NES, Famicom Gold, and Game Boy DMG
- **Smart Polyphony & 60 Hz Arpeggiator (`V`)**: Switch between Mono, 3-voice auto-routed Polyphony (`pulse1`/`pulse2`/`triangle`), and authentic 60 Hz NES chord arpeggios
- **Five-track pattern editor (`I`)**: Chain 16-step bars, link repeated patterns, add instruments and effects, audition, and save an editable `.nau` copy. Opening a tracker score with `I` loads its order and patterns.
- **Mouse-Clickable Retro Soundboard & Transport**: Clickable Prev/Play/Stop/Next, Viz/Theme/Seq buttons, and `F1–F6` SFX pads
- **MIDI → `.nau` Importer**: Convert Standard MIDI files (`.mid`) via `nesaudio import song.mid` (pure Python, zero extra dependencies)

## 📦 Installation

### Requirements
- Python 3.10 or higher
- Windows, Linux, or macOS
- Audio output device (for live playback; offline rendering and tests work headless)

### Install from source

```bash
# Clone the repository
cd nesaudio

# Install package and dependencies
pip install -e .

# Or include dev tools (pytest, ruff, mypy)
pip install -e ".[dev]"
```

### Optional NSF/NSFe support

No native emulator is required for `.nau`, MIDI, or WAV. For native driver playback, install a current shared build of Game Music Emu matching Python's architecture (`libgme0` on Debian/Ubuntu, `game-music-emu` on Homebrew). On Windows, place `gme.dll` in `%USERPROFILE%\.nesaudio\lib` or set `NESAUDIO_GME` to the absolute library path. No game music files or emulator binaries are bundled.

Put files you have permission to use in `music/` or pass their paths directly. Subtracks are numbered from 1. Use `Ctrl+Up`/`Ctrl+Down` in the player to switch. Native audio comes from the emulator's mix, not an editable score: takeover, individual traces, piano-roll editing and stems are for `.nau`. When no length is supplied the emulator uses its estimated play length.

## 🚀 Quick Start

### Unified CLI

```bash
# Launch the interactive Textual TUI (default)
nesaudio
python -m nesaudio

# List all available .nau songs
nesaudio list

# Play a song (by path, filename, or stem)
nesaudio play mario_overworld
nesaudio play music/metal_onslaught.nau --loop
nesaudio play dragon_slayer_extended --profile studio
nesaudio play skywire_01_sunforge_riders --profile studio
nesaudio play example.nsfe --track 2

# Render one or all songs offline to 16-bit WAV
nesaudio render mario_overworld -o mario.wav
nesaudio render night_stalker_extended --stems -o night.wav
nesaudio render example.nsf --track 3 --seconds 30 -o preview.wav
nesaudio render --all

# Validate .nau files
nesaudio validate --all

# Import a Standard MIDI (.mid) file into .nau format
nesaudio import song.mid -o music/song.nau

# Compare against an authorized reference, locally
nesaudio compare song.nau reference.nau
nesaudio compare song.nau reference.wav
```

**Audio profiles** (`--profile` for play/render, `Ctrl+O` then `Tab` in the app):

- `classic` (default): mono, softened attack/release edges, re-articulation gaps and soft limiting.
- `authentic`: mono with hard gates, pulse phase reset, frame-clocked decay, fixed triangle level and no added articulation gap or soft limiting. This is a stricter synthesis model, not cycle-exact console emulation.
- `studio`: stereo with per-voice pan, bass/treble EQ, delay and room reverb. Arrows select and adjust controls in the mixer. Mono devices receive a downmix; WAV recordings preserve stereo.

`--stems` writes a sibling `<output>_stems` directory. `--seconds` bounds rendering (default 900 seconds). `compare` pairs onsets within 50 ms by voice for `.nau` references and reports pitch/hit, patch, timing and overlap differences. WAV comparison uses a ±2 s alignment search and 40 ms spectral windows. It measures audible similarity, not transcription correctness.

### TUI Controls

| Category | Keys | Action |
|---|---|---|
| **Play Notes / Noise** | `A S D F G H J K L` / `W E T Y U O P` | White/black piano keys (or Noise periods `0–15` when Noise is selected) |
| **Octave & Play Mode** | `Z` / `X` · `V` | Octave down/up · Cycle **Mono → 3-Voice Poly → 60 Hz Arp** |
| **Select Channel** | `1`–`5` (or click card) | Pulse 1 / Pulse 2 / Triangle / Noise / DMC |
| **Mixer & Hardware** | `C` · `M` / `N` | Cycle duty/mode · Mute / Solo selected channel |
| | `-` / `=` · `[` / `]` | Channel volume · Master volume |
| | `F11` / `F12` | Toggle NTSC/PAL clock · Authentic Triangle fixed hardware volume |
| **Music Player** | `B` · `,` / `.` | Open Song Browser · Previous / Next track in playlist |
| | `Space` · `0` · `←` / `→` | Play/Pause · Stop · Seek ±5s |
| | `Tab` · `F9` / `F10` | Toggle loop · Playback speed `0.5x–2.0x` |
| **Performance** | `Enter` · `Ctrl+A` / `Ctrl+B` / `Ctrl+L` | Take/return voice · Practice start/end/clear |
| **Sound** | `Ctrl+D` · `Ctrl+O` | Instrument designer · Profiles and mixer |
| **Piano roll** | Click · Shift+click · `Ctrl+E` | Seek · Edit selected voice · Edit at playhead |
| **Display** | `Ctrl+F` · `Ctrl+R` | Focus view · CRT scanlines |
| **Visuals & Compose** | `F7` · `F8` · `I` · `?` | Cycle Theme · Cycle Visualizer · Step Sequencer · Help overlay |
| **SFX, Record & Quit** | `F1`–`F6` · `R` · `Q`/`Esc` | Jump/Coin/Power-up/Shoot/Hit/Explosion · WAV Record · Quit |

**Tracker:** Arrows move; Space toggles a step, `-`/`=` changes pitch or drum, `H` holds, `Tab` cycles patches, `E` cycles effects and `D` opens the designer. `Ctrl+N` inserts an empty bar, `Ctrl+D` copies, `Ctrl+R` links a repeat and `Ctrl+X` removes a bar. `PageUp`/`PageDown` navigate, `L` sets the loop bar, `,`/`.` adjust tempo, `P` previews and `S` saves a new copy to `music/`. Editing a linked pattern updates every occurrence. Piano-roll edits instead produce an expanded, independent score.

Preferences, playlists, favorites and the live patch are stored locally in `~/.nesaudio/settings.json`. Recordings go to `recordings/`. Sound effects run in live mode (`0` stops the song).

## 📖 Creating `.nau` Music Files

See [`docs/NAU_FORMAT.md`](docs/NAU_FORMAT.md) for the complete specification (seconds and beat-grid timing, loop points, PAL/NTSC regions, per-note duty/decay/slides/vibrato, and DMC/DPCM samples).

## 🛠️ Project Structure

```
nesaudio/
├── nesaudio/
│   ├── __main__.py        # Entry point delegating to CLI
│   ├── cli.py             # Unified CLI (tui, list, play, render, validate)
│   ├── config.py          # Audio, NES, UI, and color constants
│   ├── audio/             # APU constants, waveforms, channels, mixer, scheduler, spectrum, recorder, render
│   ├── music/             # .nau parser, pitch utilities, MusicPlayer, song library discovery
│   ├── presets/           # Sample-accurate NES sound effects
│   └── ui/                # Textual app, SongBrowserScreen, and widgets
├── music/                 # 34 bundled .nau music files
├── docs/                  # NAU format documentation
├── tests/                 # Unit, audio, CLI, and headless Textual UI tests
└── pyproject.toml         # Package metadata, bundling, ruff/mypy/pytest config
```

## 🔧 Troubleshooting

- **Linux PortAudio missing**: `sudo apt-get install libportaudio2 portaudio19-dev python3-dev`
- **Terminal display issues**: Use a 256-color terminal (Windows Terminal, iTerm2, Kitty, Alacritty) at least 80×24.

## 📝 License

This project is licensed under the MIT License.
