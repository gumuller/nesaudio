# .nau File Format Specification

The `.nau` (NES Audio) format is a YAML-based file format for storing NES-style music compositions.

## Basic Structure

```yaml
title: "Song Title"
composer: "Composer Name"
tempo: 120                    # Beats per minute (must be > 0)
time_signature: "4/4"         # Time signature
duration: 0.0                 # Optional, auto-calculated if omitted
loop_start: 4.0               # Optional loop-point in seconds (or loop_start_beat)
region: "ntsc"                # Optional: "ntsc" (default) or "pal"

samples:                      # Optional DMC sample bank
  kick:
    data: [0.0, 0.8, -0.6, 0.2]       # Normalized PCM floats in [-1.0, 1.0]
  snare_dpcm:
    dpcm: "qqqqqg=="                  # Base64 (or byte list) 1-bit NES DPCM
    rate_index: 15                    # 0..15 hardware DMC rate index
    initial_level: 64                 # 0..127 initial delta counter

channels:
  # Channel definitions here
```

## Channel Types

### Pulse Channels (pulse1, pulse2)

```yaml
pulse1:
  enabled: true
  duty_cycle: 0.5             # 0.125, 0.25, 0.5, or 0.75
  volume: 0.8                 # 0.0 to 1.0
  notes:
    - time: 0.0               # Start time in seconds (or use `beat`)
      pitch: "C4"             # Scientific pitch notation, Hz, or "REST"
      duration: 0.5           # Duration in seconds (or use `beats`)
      volume: 1.0             # Optional note volume multiplier
      duty_cycle: 0.25        # Optional per-note duty override
      decay: 0.3              # Optional 4-bit stepped volume decay (seconds)
      slide_to: "G4"          # Optional pitch slide target
      vibrato_depth: 0.25     # Optional vibrato depth (semitones)
      vibrato_rate: 6.0       # Optional vibrato rate (Hz)
      legato: false           # Optional: omit re-articulation gap from prior note
```

### Triangle Channel

```yaml
triangle:
  enabled: true
  volume: 0.7
  notes:
    - time: 0.0
      pitch: "C3"
      duration: 1.0
      slide_to: "G2"          # Optional pitch slide
      vibrato_depth: 0.1      # Optional vibrato
      vibrato_rate: 5.0
```

### Noise Channel

```yaml
noise:
  enabled: true
  volume: 0.5
  mode: "random"              # "random" or "periodic"
  notes:
    - time: 0.0
      period: 8               # 0-15 (lower = higher pitch)
      duration: 0.2
      mode: "periodic"        # Optional per-note mode override
      decay: 0.15             # Optional 4-bit stepped volume decay (seconds)
```

### DMC Channel

```yaml
dmc:
  enabled: true
  volume: 0.8
  samples:
    - time: 0.0
      sample_id: "kick"       # References key in top-level `samples:`
      duration: 0.2
      volume: 1.0
```

## Pitch Notation

Use scientific pitch notation:
- Format: `NOTE + OCTAVE` (e.g., "C4", "A#5", "Db3")
- Notes: C, D, E, F, G, A, B
- Sharps: C#, D#, F#, G#, A#
- Flats: Db, Eb, Gb, Ab, Bb
- Rest: "REST"
- Frequency: Direct Hz value (e.g., 440.0)

## Timing: seconds or the tempo grid

Each note/event may be positioned and sized in **either** of two ways, and the
two styles can be mixed freely within a file:

| Field | Meaning | Unit |
|-------|---------|------|
| `time` | Start position | seconds |
| `duration` | Length | seconds |
| `beat` | Start position | beats (converted with `tempo`) |
| `beats` | Length | beats (converted with `tempo`) |

Beat values are converted to seconds using the song `tempo` (BPM), where one
beat = `60 / tempo` seconds. Writing on the beat grid keeps a piece locked to
its true tempo and is the recommended way to transcribe music:

```yaml
tempo: 100          # 1 beat = 0.6 s
channels:
  pulse1:
    duty_cycle: 0.5
    notes:
      # A quarter note on beat 0, an eighth note on beat 1, etc.
      - {beat: 0.0, pitch: "E5", beats: 1.0}
      - {beat: 1.0, pitch: "C5", beats: 0.5}
      - {beat: 1.5, pitch: "G5", beats: 0.5}
```

If both `time` and `beat` are present, `time` wins; likewise `duration` takes
precedence over `beats`. Files that only use `time`/`duration` keep working
unchanged.

## Reproduction accuracy

Playback is sample-accurate: note events are triggered inside the audio
callback by sample index, so onsets are not quantized to the UI frame rate.
Pitches are snapped to the NES 11-bit timer, pulse waves are band-limited, the
triangle uses the 16-level staircase, noise uses the hardware LFSR + period
table, and the channels are combined with the console's non-linear mixer and
analog filter chain.

`loop_start` is the point **after the intro** to return to on subsequent plays.
Loops wrap at `duration` inside the audio block. Non-looped renders retain a
250 ms release tail. Give sparse arrangements an explicit duration so final rests
are preserved. Event volumes must be finite, non-negative multipliers.

## Instruments and section labels

The built-in pitched instruments are `lead`, `bass`, `pluck`, `brass` and `echo`.
Set `instrument` on a channel or override it per note. Each `duty` or `envelope`
value lasts one regional frame (60 Hz NTSC, 50 Hz PAL); the last value holds.
Envelope steps are 4-bit levels from 0 to 15. Vibrato delay and decay are seconds.

```yaml
title: "Signal"
genre: "Original"
tempo: 120
duration: 4
loop_start_beat: 4
sections:
  - {beat: 0, name: Intro}
  - {time: 2, name: Pulse}
instruments:
  reed:
    duty: [0.125, 0.25, 0.5]
    envelope: [6, 11, 15, 13, 11]
    vibrato_delay: 0.12
    vibrato_depth: 0.2
    vibrato_rate: 5
channels:
  pulse1:
    instrument: reed
    notes:
      - {beat: 0, pitch: D4, beats: 2, slide_to: A4}
      - {beat: 4, pitch: F4, beats: 1, instrument: pluck}
  dmc:
    samples:
      - {beat: 4, sample_id: kick, beats: 0.5}
```

The synthesized DPCM bank provides `kick`, `snare`, `hat`, `tom`, `clap` and
`zap`. A custom sample with the same name takes precedence.

## Tracker scores

Use `tracker` **instead of** `channels`. Each order entry plays one four-beat
bar. Pattern names double as section labels. Repeated names share their edits.
Omitted tracks are silent. The tracker computes the full duration including rests.

```yaml
title: "Lanterns"
tempo: 120
loop_start_beat: 4
tracker:
  order: [Intro, Glow, Glow]
  patterns:
    Intro:
      pulse1: "D4:echo - - - . . . . A4:echo - - - . . . ."
    Glow:
      pulse1: "D5:lead - . . C5 . A4 . G4:pluck . A4 . F4::slide - - -"
      triangle: "D2 . A2 . D3 . . . G2 . D3 . A2 . . ."
      noise: "2 . 3 . 6 . 3 . 2 . 3 . 6 . 2 ."
      dmc: "kick . . . snare . . . kick . kick . snare . . ."
```

Each row is a quoted string of 16 whitespace-separated steps. Use `.` for a
rest, `-` to extend the preceding event, and `pitch:instrument:effect` for
pitched notes. `A4::vib` omits the instrument. Effects are `accent`, `short`,
`slide` (one octave up), `vib` and `tie`. For Noise use periods `0`–`15`;
for DMC use a kit name. Percussion supports `accent` and `short` only.

## Examples

See the `music/` directory for complete examples.

---

For more information, see README.md
