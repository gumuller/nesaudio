# 🎮 NESAUDIO - Quick Start Guide

## 🚀 Running NESAUDIO

### Interactive TUI (default)

```bash
python -m nesaudio
# or if installed on PATH:
nesaudio
```

### CLI Commands

```bash
# Browse all 20 bundled .nau songs
nesaudio list

# Play a song directly
nesaudio play mario_overworld
nesaudio play metal_onslaught --loop

# Export a song (or all songs) to WAV offline
nesaudio render mario_overworld -o mario.wav
nesaudio render --all

# Validate .nau files
nesaudio validate --all

# Import a Standard MIDI (.mid) file into .nau
nesaudio import song.mid -o music/song.nau
```

## 🎹 TUI Controls

- **Piano Keys / Noise Periods**: `A–L` & `W–P` · **Octave**: `Z` / `X` · **Play Mode**: `V` (`MONO` / `POLY-3` / `60 Hz ARP`)
- **Channel Select**: `1`–`5` (or click card) · **Mixer**: `C` duty/mode, `M` mute, `N` solo, `-`/`=` ch vol, `[`/`]` master vol, `F11` NTSC/PAL, `F12` HW Triangle
- **Song Player**: `B` browse songs, `,`/`.` prev/next, `Space` play/pause, `0` stop, `←`/`→` seek ±5s, `Tab` loop, `F9`/`F10` speed `0.5x–2.0x`
- **Visuals & Compose**: `F7` themes (NES / Famicom / Game Boy DMG), `F8` visualizers (Spectrum / Braille Oscilloscope / Piano Roll / Split), `I` 16-Step Sequencer, `?` Help
- **SFX, Record & Exit**: `F1`–`F6` (or click SFX pads), `R` WAV record, `Q`/`Esc` quit

## 🧪 Verify Your Setup

```bash
pip install -e ".[dev]"
python -m pytest -q
```

For full `.nau` syntax documentation, see [`docs/NAU_FORMAT.md`](docs/NAU_FORMAT.md).
