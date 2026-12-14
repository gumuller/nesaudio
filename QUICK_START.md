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
# Browse all 34 bundled .nau songs and local NSF/NSFe files
nesaudio list

# Play a song directly
nesaudio play mario_overworld
nesaudio play metal_onslaught --loop
nesaudio play dragon_slayer_extended --profile studio
nesaudio play skywire_01_sunforge_riders --profile studio
nesaudio play example.nsfe --track 2   # optional Game Music Emu backend

# Export a song (or all songs) to WAV offline
nesaudio render mario_overworld -o mario.wav
nesaudio render night_stalker_extended --stems -o night.wav
nesaudio render --all

# Validate .nau files
nesaudio validate --all

# Import a Standard MIDI (.mid) file into .nau
nesaudio import song.mid -o music/song.nau
nesaudio compare music/song.nau reference.wav
```

## 🎹 TUI Controls

- **Listen**: `B` opens the cartridge shelf. `Space` previews, `Enter` plays, `F` stars, `V` filters favorites, `C` cycles genres. `N` creates a list, `A` toggles membership, `L` cycles lists.
- **Perform**: Select a channel while a `.nau` song plays, then `Enter` to play that part yourself. `Enter` again gives it back. `Ctrl+A`, `Ctrl+B` and `Ctrl+L` set/clear a practice loop. Channel 5 maps the drum kit to `A S D F G H`.
- **Compose**: `I` opens the tracker. Space enters steps, `Tab` changes instrument, `E` changes effect, `H` holds. `Ctrl+N/D/R/X` inserts, copies, links or removes a bar. `P` previews, `S` saves a copy. Shift+click the piano roll or press `Ctrl+E` to edit a note.
- **Sound & display**: `Ctrl+O` opens the mixer (`Tab` changes profile), `Ctrl+D` designs a live patch, `Ctrl+F` focuses the visualizer and `Ctrl+R` toggles scanlines.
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
