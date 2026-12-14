"""
Pure-Python Standard MIDI File (SMF Format 0 & 1) to .nau importer.

Requires zero external dependencies beyond the Python standard library.
Maps up to three melodic/bass voices onto NES ``pulse1``, ``pulse2``, and
``triangle`` channels (ordered by average pitch) and maps General MIDI channel
10 percussion onto the NES ``noise`` channel.
"""

from dataclasses import dataclass
import json
from pathlib import Path
import struct
from typing import Dict, List, Optional, Tuple

from .export import write_nau
from .pitch import SEMITONE_TO_NOTE

# General MIDI drum note -> (NES noise period 0..15, duration_s, decay_s)
_GM_DRUM_MAP: Dict[int, Tuple[int, float, float]] = {
    35: (13, 0.10, 0.08),  # Acoustic Bass Drum
    36: (12, 0.10, 0.08),  # Bass Drum 1
    38: (6, 0.14, 0.10),   # Acoustic Snare
    40: (5, 0.14, 0.10),   # Electric Snare
    39: (5, 0.12, 0.09),   # Hand Clap
    42: (2, 0.06, 0.04),   # Closed Hi-Hat
    44: (2, 0.06, 0.04),   # Pedal Hi-Hat
    46: (3, 0.18, 0.14),   # Open Hi-Hat
    49: (4, 0.30, 0.25),   # Crash Cymbal
    51: (3, 0.18, 0.14),   # Ride Cymbal
    41: (11, 0.12, 0.09),  # Low Floor Tom
    45: (9, 0.12, 0.09),   # Low Tom
    48: (7, 0.10, 0.08),   # Hi-Mid Tom
}


@dataclass
class _RawMidiNote:
    track: int
    channel: int
    note: int
    velocity: int
    start_tick: int
    end_tick: int


def _read_vlq(data: bytes, pos: int) -> Tuple[int, int]:
    val = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        val = (val << 7) | (byte & 0x7F)
        if not (byte & 0x80):
            break
    return val, pos


def _midi_note_to_pitch(midi_note: int) -> str:
    octave = (midi_note // 12) - 1
    semitone = midi_note % 12
    return f"{SEMITONE_TO_NOTE[semitone]}{octave}"


def _parse_smf(raw: bytes) -> Tuple[int, List[Tuple[int, int]], List[_RawMidiNote], Optional[str]]:
    """Parse SMF bytes -> (tpqn, tempo_changes[(tick, usec_per_qn)], notes, title)."""
    if len(raw) < 14 or raw[:4] != b"MThd":
        raise ValueError("Invalid MIDI file: missing MThd header")

    header_len = struct.unpack(">I", raw[4:8])[0]
    fmt, ntrks, division = struct.unpack(">HHH", raw[8:14])
    if fmt not in (0, 1):
        raise ValueError(f"Unsupported MIDI format {fmt} (only formats 0 and 1 are supported)")
    if division & 0x8000:
        raise ValueError("SMPTE timecode MIDI division is not supported")

    tpqn = max(1, division)
    pos = 8 + header_len

    tempo_changes: List[Tuple[int, int]] = [(0, 500_000)]  # default 120 BPM
    notes: List[_RawMidiNote] = []
    title: Optional[str] = None

    for trk_idx in range(ntrks):
        if pos + 8 > len(raw) or raw[pos:pos + 4] != b"MTrk":
            break
        chunk_len = struct.unpack(">I", raw[pos + 4:pos + 8])[0]
        pos += 8
        end = min(len(raw), pos + chunk_len)

        tick = 0
        running_status = 0
        active: Dict[Tuple[int, int], Tuple[int, int]] = {}  # (ch, note) -> (start_tick, vel)

        while pos < end:
            delta, pos = _read_vlq(raw, pos)
            tick += delta
            if pos >= end:
                break

            status = raw[pos]
            if status & 0x80:
                pos += 1
                if status < 0xF0:
                    running_status = status
            else:
                status = running_status

            if status == 0xFF:  # Meta event
                if pos >= end:
                    break
                meta_type = raw[pos]
                pos += 1
                meta_len, pos = _read_vlq(raw, pos)
                meta_data = raw[pos:pos + meta_len]
                pos += meta_len
                if meta_type == 0x51 and len(meta_data) == 3:
                    usec = (meta_data[0] << 16) | (meta_data[1] << 8) | meta_data[2]
                    tempo_changes.append((tick, max(1, usec)))
                elif meta_type == 0x03 and title is None and meta_data:
                    decoded = meta_data.decode("utf-8", errors="ignore").strip()
                    if decoded:
                        title = decoded
                elif meta_type == 0x2F:
                    break
            elif status in (0xF0, 0xF7):  # SysEx
                syx_len, pos = _read_vlq(raw, pos)
                pos += syx_len
            else:
                msg_type = status & 0xF0
                ch = status & 0x0F
                if msg_type in (0xC0, 0xD0):
                    pos += 1
                elif msg_type in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
                    if pos + 2 > end:
                        break
                    d1, d2 = raw[pos], raw[pos + 1]
                    pos += 2
                    if msg_type == 0x90 and d2 > 0:
                        if (ch, d1) in active:
                            st, vel = active.pop((ch, d1))
                            if tick > st:
                                notes.append(_RawMidiNote(trk_idx, ch, d1, vel, st, tick))
                        active[(ch, d1)] = (tick, d2)
                    elif msg_type == 0x80 or (msg_type == 0x90 and d2 == 0):
                        if (ch, d1) in active:
                            st, vel = active.pop((ch, d1))
                            if tick > st:
                                notes.append(_RawMidiNote(trk_idx, ch, d1, vel, st, tick))
                else:
                    break

        for (ch, note_num), (st, vel) in active.items():
            notes.append(_RawMidiNote(trk_idx, ch, note_num, vel, st, max(st + tpqn // 4, tick)))

        pos = end

    tempo_changes.sort(key=lambda t: t[0])
    return tpqn, tempo_changes, notes, title


def _ticks_to_seconds_fn(tpqn: int, tempo_changes: List[Tuple[int, int]]):
    # Precompute cumulative time at each tempo change point.
    segments: List[Tuple[int, float, int]] = []  # (tick, sec_at_tick, usec_per_qn)
    cur_sec = 0.0
    prev_tick = 0
    prev_usec = tempo_changes[0][1] if tempo_changes else 500_000
    segments.append((0, 0.0, prev_usec))
    for tick, usec in tempo_changes[1:]:
        if tick > prev_tick:
            cur_sec += (tick - prev_tick) * (prev_usec / 1_000_000.0) / tpqn
            prev_tick = tick
        prev_usec = usec
        segments.append((tick, cur_sec, prev_usec))

    def convert(t: int) -> float:
        seg_tick, seg_sec, seg_usec = segments[0]
        for st, ss, su in segments:
            if st <= t:
                seg_tick, seg_sec, seg_usec = st, ss, su
            else:
                break
        return seg_sec + (t - seg_tick) * (seg_usec / 1_000_000.0) / tpqn

    return convert


def _monophonize(events: List[Tuple[float, float, int, float]]) -> List[Tuple[float, float, int, float]]:
    """Trim overlapping notes on a single NES channel cleanly (highest-note priority)."""
    if not events:
        return []
    ordered = sorted(events, key=lambda e: (e[0], -e[2]))
    out: List[Tuple[float, float, int, float]] = []
    for start, dur, note_num, vol in ordered:
        if out:
            p_start, p_dur, p_note, p_vol = out[-1]
            if abs(start - p_start) < 0.005:
                # Same chord onset -> keep higher melody note.
                continue
            if p_start + p_dur > start:
                out[-1] = (p_start, max(0.02, start - p_start), p_note, p_vol)
        out.append((start, max(0.02, dur), note_num, vol))
    return out


def import_midi_to_nau(midi_path: str, out_path: Optional[str] = None,
                       title: Optional[str] = None) -> str:
    """Convert a Standard MIDI File (.mid) into a validated .nau file."""
    src = Path(midi_path)
    if not src.is_file():
        raise FileNotFoundError(f"MIDI file not found: {src}")

    tpqn, tempo_changes, raw_notes, detected_title = _parse_smf(src.read_bytes())
    if not raw_notes:
        raise ValueError(f"No note events found in MIDI file: {src}")

    t2s = _ticks_to_seconds_fn(tpqn, tempo_changes)
    initial_tempo = next(usec for tick, usec in reversed(tempo_changes) if tick == 0)
    bpm = round(60_000_000.0 / initial_tempo, 6)

    # Group melodic notes by (track, channel) and separate percussion (MIDI ch 9).
    melodic_groups: Dict[Tuple[int, int], List[Tuple[float, float, int, float]]] = {}
    drum_events: List[Tuple[float, int, float, float, float]] = []

    for rn in raw_notes:
        st = t2s(rn.start_tick)
        dur = max(0.03, t2s(rn.end_tick) - st)
        vol = round(max(0.2, min(1.0, rn.velocity / 127.0)), 2)
        if rn.channel == 9:
            period, d_dur, d_dec = _GM_DRUM_MAP.get(rn.note, (7, 0.09, 0.07))
            drum_events.append((st, period, d_dur, vol, d_dec))
        else:
            melodic_groups.setdefault((rn.track, rn.channel), []).append((st, dur, rn.note, vol))

    # Rank groups by note count, then assign highest avg pitch -> pulse1, lowest -> triangle.
    top_groups = sorted(melodic_groups.values(), key=len, reverse=True)[:3]
    ranked_by_pitch = sorted(
        top_groups,
        key=lambda grp: sum(n[2] for n in grp) / max(1, len(grp)),
        reverse=True,
    )

    nes_channels: Dict[str, List[Tuple[float, float, int, float]]] = {}
    if len(ranked_by_pitch) == 1:
        nes_channels["pulse1"] = _monophonize(ranked_by_pitch[0])
    elif len(ranked_by_pitch) == 2:
        nes_channels["pulse1"] = _monophonize(ranked_by_pitch[0])
        nes_channels["triangle"] = _monophonize(ranked_by_pitch[1])
    elif len(ranked_by_pitch) >= 3:
        nes_channels["pulse1"] = _monophonize(ranked_by_pitch[0])
        nes_channels["pulse2"] = _monophonize(ranked_by_pitch[1])
        nes_channels["triangle"] = _monophonize(ranked_by_pitch[2])

    song_title = title or detected_title or src.stem.replace("_", " ").title()
    dest = Path(out_path) if out_path else src.with_suffix(".nau")
    if dest.resolve() == src.resolve():
        raise ValueError("MIDI input and .nau output must be different files")

    lines = [
        f"# Imported from MIDI: {src.name}",
        f"title: {json.dumps(song_title, ensure_ascii=False)}",
        'composer: "MIDI Import"',
        f"tempo: {bpm}",
        'time_signature: "4/4"',
        "",
        "channels:",
    ]

    for ch_name, duty, vol_default in (
        ("pulse1", 0.5, 0.85),
        ("pulse2", 0.25, 0.6),
        ("triangle", None, 0.75),
    ):
        evs = nes_channels.get(ch_name)
        if not evs:
            continue
        lines.append(f"  {ch_name}:")
        lines.append("    enabled: true")
        if duty is not None:
            lines.append(f"    duty_cycle: {duty}")
        lines.append(f"    volume: {vol_default}")
        lines.append("    notes:")
        for st, dur, note_num, vol in evs:
            pitch = _midi_note_to_pitch(note_num)
            lines.append(
                f'      - {{time: {st:.4f}, pitch: "{pitch}", duration: {dur:.4f}, volume: {vol}}}'
            )
        lines.append("")

    if drum_events:
        drum_events.sort(key=lambda e: e[0])
        lines.append("  noise:")
        lines.append("    enabled: true")
        lines.append('    mode: "random"')
        lines.append("    volume: 0.45")
        lines.append("    notes:")
        for st, period, dur, vol, dec in drum_events:
            lines.append(
                f"      - {{time: {st:.4f}, period: {period}, duration: {dur:.4f}, volume: {vol}, decay: {dec:.4f}}}"
            )
        lines.append("")

    return str(write_nau(dest, "\n".join(lines).rstrip() + "\n"))
