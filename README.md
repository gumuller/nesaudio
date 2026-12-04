# 🎮 NESAUDIO

**NES-style Terminal Audio Application**

A Python-based terminal application that brings the iconic sound of the Nintendo Entertainment System (2A03/2A07 APU) to your command line. Generate live NES-style audio, play or render custom `.nau` music files, and experience authentic 8-bit synthesis with a real-time spectrum analyzer.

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
- **Interactive TUI Mixer**: Adjust per-channel volume, mute, pulse duty cycle, noise mode, and master volume live

### 🎵 Music Playback & Offline Rendering
- **Custom `.nau` Format**: Human-readable YAML music format supporting both second-based and tempo beat-grid timing, loop points, NTSC/PAL clocks, per-note duty/decay/slides/vibrato, and DMC samples
- **In-App Song Browser & Transport**: Press `B` in the TUI to browse, load, play/pause, loop, and monitor `.nau` tracks
- **20 Bundled Songs**: Complete public-domain classical & folk works (Bach BWV 846, Petzold/Bach Minuet in G, Mozart K. 525, Beethoven *Für Elise*, *Korobeiniki*), original NES metal tracks, and chiptune demos
- **Deterministic Offline WAV Export**: Render `.nau` tracks directly to 16-bit WAV via `nesaudio render`

### 🎨 Real-time Visualization, Sequencer & Themes
- **4 Visualizer Modes (`F8`)**: Logarithmic **Spectrum Analyzer**, high-res **Unicode Braille Oscilloscope** (`2×4` sub-pixel dots with rising-edge trigger), scrolling **Live Piano Roll**, and **Split View** (Spectrum + Oscilloscope)
- **Auto-Lit Piano Keyboard & Peak VU Meters**: Watch notes dance across the keyboard during `.nau` playback, with per-channel peak VU meters and Solo/Mute badges
- **3 Switchable Retro Themes (`F7`)**: Classic NES, Famicom Gold, and Game Boy DMG
- **Smart Polyphony & 60 Hz Arpeggiator (`V`)**: Switch between Mono, 3-voice auto-routed Polyphony (`pulse1`/`pulse2`/`triangle`), and authentic 60 Hz NES chord arpeggios
- **16-Step Pattern Sequencer (`I`)**: Compose 4-track patterns with live loop preview and export directly to `.nau`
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

# Render one or all songs offline to 16-bit WAV
nesaudio render mario_overworld -o mario.wav
nesaudio render --all

# Validate .nau files
nesaudio validate --all

# Import a Standard MIDI (.mid) file into .nau format
nesaudio import song.mid -o music/song.nau
```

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
| **Visuals & Compose** | `F7` · `F8` · `I` · `?` | Cycle Theme · Cycle Visualizer · Step Sequencer · Help overlay |
| **SFX, Record & Quit** | `F1`–`F6` · `R` · `Q`/`Esc` | Jump/Coin/Power-up/Shoot/Hit/Explosion · WAV Record · Quit |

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
├── music/                 # 20 bundled .nau music files
├── docs/                  # NAU format documentation
├── tests/                 # Unit, audio, CLI, and headless Textual UI tests
└── pyproject.toml         # Package metadata, bundling, ruff/mypy/pytest config
```

## 🔧 Troubleshooting

- **Linux PortAudio missing**: `sudo apt-get install libportaudio2 portaudio19-dev python3-dev`
- **Terminal display issues**: Use a 256-color terminal (Windows Terminal, iTerm2, Kitty, Alacritty) at least 80×24.

## 📝 License

This project is licensed under the MIT License.
