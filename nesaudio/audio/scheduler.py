"""
Sample-accurate event & sound-effect schedulers.

Both schedulers are driven directly from inside the audio callback so every
note onset, pitch sweep, and preset sound effect is locked to the sample clock
without UI jitter, ``time.sleep`` threads, or cross-thread channel races.
"""

from bisect import bisect_left
from dataclasses import dataclass
from typing import Dict, List, Optional

from ..music.instruments import Instrument
from ..music.parser import Song


@dataclass
class ScheduledEvent:
    """A single channel action to apply at a precise sample position."""
    sample: int
    channel: str
    kind: str  # "note_on", "note_off", "noise_on", "dmc_on", "sfx_sweep", "sfx_restore"
    frequency: float = 0.0
    volume: float = 1.0
    duty_cycle: float = 0.5
    period: int = 8
    mode: str = "random"
    duration_samples: int = 0
    sample_id: str = "default"
    decay: Optional[float] = None
    slide_frequency: float = 0.0
    vibrato_depth: float = 0.0
    vibrato_rate: float = 0.0
    sweep_period: int = 0
    sweep_negate: bool = False
    sweep_shift: int = 0
    base_sample: int = 0
    base_duration_samples: int = 0
    instrument: Optional[Instrument] = None
    vibrato_delay: float = 0.0


# Apply note_off/restore before note_on when two events land on the same sample.
_KIND_ORDER = {
    "note_off": 0,
    "sfx_restore": 0,
    "note_on": 1,
    "noise_on": 1,
    "dmc_on": 1,
    "sfx_sweep": 2,
}

# Extra samples appended after the last event so envelope releases don't get cut.
_TAIL_SECONDS = 0.25

# Short gap before a touching non-legato note so repeated pitches articulate cleanly.
_ARTICULATION_GAP_SECONDS = 0.004


class EventScheduler:
    """Holds sample-indexed song events and applies them to the channels on demand."""

    def __init__(self, sample_rate: int):
        self.sample_rate = sample_rate
        self.events: List[ScheduledEvent] = []
        self.index = 0
        self.total_samples = 0
        self.base_total_samples = 0
        self.song_samples = self.base_song_samples = 0
        self._by_channel: dict[str, list[ScheduledEvent]] = {}
        self.loop_start_sample = 0
        self.base_loop_start_sample = 0
        self.speed = 1.0
        self.playing = False
        self.loop = False

    # -- Building -----------------------------------------------------------

    def load_song(self, song: Song, *, strict: bool = False, native: bool = False):
        """Flatten a :class:`Song` into a sorted list of sample-indexed events."""
        sr = self.sample_rate
        song_end = int(round(song.duration * sr))
        gap_samples = max(1, int(round(_ARTICULATION_GAP_SECONDS * sr)))
        events: List[ScheduledEvent] = []

        for channel_name, channel_data in song.channels.items():
            if not channel_data.enabled:
                continue

            if channel_name in ("pulse1", "pulse2", "triangle"):
                sorted_notes = sorted(
                    (n for n in channel_data.notes if n.frequency > 0 and n.duration > 0),
                    key=lambda n: n.time,
                )
                for idx, note in enumerate(sorted_notes):
                    start = int(round(note.time * sr))
                    end = min(song_end, int(round((note.time + note.duration) * sr)))
                    if end <= start:
                        continue
                    dur_samples = end - start

                    # Re-articulate touching consecutive notes unless legato is requested.
                    if idx + 1 < len(sorted_notes):
                        nxt = sorted_notes[idx + 1]
                        nxt_start = int(round(nxt.time * sr))
                        if start < nxt_start <= end:
                            cut = 0 if strict or nxt.legato else min(gap_samples, max(1, dur_samples // 4))
                            end = max(start + 1, nxt_start - cut)

                    duty = (
                        note.duty_cycle
                        if note.duty_cycle is not None
                        else channel_data.duty_cycle
                    )
                    events.append(ScheduledEvent(
                        sample=start,
                        channel=channel_name,
                        kind="note_on",
                        frequency=note.frequency,
                        volume=note.volume * channel_data.volume,
                        duty_cycle=duty,
                        duration_samples=dur_samples,
                        decay=note.decay,
                        slide_frequency=note.slide_frequency,
                        vibrato_depth=note.vibrato_depth,
                        vibrato_rate=note.vibrato_rate,
                        vibrato_delay=note.vibrato_delay,
                        instrument=song.instruments.get(note.instrument),
                    ))
                    events.append(ScheduledEvent(
                        sample=end,
                        channel=channel_name,
                        kind="note_off",
                    ))

            elif channel_name == "noise":
                for noise_note in channel_data.noise_notes:
                    start = int(round(noise_note.time * sr))
                    dur = min(song_end - start, round(noise_note.duration * sr))
                    if dur <= 0:
                        continue
                    events.append(ScheduledEvent(
                        sample=start,
                        channel=channel_name,
                        kind="noise_on",
                        volume=noise_note.volume * channel_data.volume,
                        period=noise_note.period,
                        mode=noise_note.mode if noise_note.mode is not None else channel_data.mode,
                        duration_samples=dur,
                        decay=noise_note.decay,
                    ))

            elif channel_name == "dmc":
                for sample_event in channel_data.dmc_samples:
                    start = int(round(sample_event.time * sr))
                    dur = min(song_end - start, round(sample_event.duration * sr))
                    if dur <= 0:
                        continue
                    events.append(ScheduledEvent(
                        sample=start,
                        channel=channel_name,
                        kind="dmc_on",
                        volume=sample_event.volume * channel_data.volume,
                        sample_id=sample_event.sample_id,
                        duration_samples=dur,
                    ))

        events.sort(key=lambda e: (e.sample, _KIND_ORDER.get(e.kind, 1)))
        self._by_channel.clear()
        for ev in events:
            ev.base_sample = ev.sample
            ev.base_duration_samples = ev.duration_samples
            self._by_channel.setdefault(ev.channel, []).append(ev)

        self.events = events
        self.index = 0

        self.song_samples = self.base_song_samples = song_end
        self.base_total_samples = song_end + (0 if native else int(_TAIL_SECONDS * sr))
        self.base_loop_start_sample = (
            int(round(song.loop_start * sr))
            if song.loop_start is not None
            else 0
        )
        self.total_samples = self.base_total_samples
        self.loop_start_sample = self.base_loop_start_sample
        if self.speed != 1.0:
            self.set_speed(self.speed)

    def set_speed(self, speed: float):
        """Scale event sample positions by playback speed (0.5x..2.0x) without pitch shift."""
        self.speed = float(max(0.5, min(2.0, speed)))
        for ev in self.events:
            ev.sample = int(round(ev.base_sample / self.speed))
            if ev.base_duration_samples > 0:
                ev.duration_samples = max(1, int(round(ev.base_duration_samples / self.speed)))
        self.total_samples = int(round(self.base_total_samples / self.speed))
        self.song_samples = int(round(self.base_song_samples / self.speed))
        self.loop_start_sample = int(round(self.base_loop_start_sample / self.speed))

    # -- Playback state -----------------------------------------------------

    def start(self, loop: bool = False):
        self.playing = True
        self.loop = loop
        self.index = 0

    def stop(self):
        self.playing = False
        self.index = 0

    def reset_index(self):
        self.index = 0

    def seek(self, sample_pos: int):
        """Advance/rewind event cursor to the first event at or after ``sample_pos``."""
        self.index = bisect_left(self.events, max(0, sample_pos), key=lambda event: event.sample)

    def restore_active(self, sample_pos: int, channels, *, skip: str | None = None,
                       only: str | None = None) -> None:
        """Restore just the voices crossing a seek, loop or performer hand-off."""
        for name, events in self._by_channel.items():
            if name == skip or (only and name != only):
                continue
            index = bisect_left(events, sample_pos, key=lambda e: e.sample)
            if not index or (index < len(events) and events[index].sample == sample_pos):
                continue
            event = events[index - 1]
            elapsed = sample_pos - event.sample
            if event.kind == "note_off" or elapsed >= event.duration_samples:
                continue
            self._apply(event, channels)
            channel = channels.get_channel(name)
            while elapsed > 0 and channel.active:
                count = min(elapsed, 8192)
                channel.generate(count)
                elapsed -= count

    # -- Callback-driven application ---------------------------------------

    def peek_next_sample(self) -> Optional[int]:
        if self.index < len(self.events):
            return self.events[self.index].sample
        return None

    def apply_due(self, sample_pos: int, channels, skip: str | None = None):
        """Apply every event whose sample index is <= ``sample_pos``."""
        while self.index < len(self.events) and self.events[self.index].sample <= sample_pos:
            if self.events[self.index].channel != skip:
                self._apply(self.events[self.index], channels)
            self.index += 1

    def _apply(self, event: ScheduledEvent, channels):
        channel = channels.get_channel(event.channel)
        if channel is None:
            return

        if event.kind == "note_on":
            if hasattr(channel, "sweep"):
                channel.sweep.reset()
            if hasattr(channel, "clear_modulation"):
                channel.clear_modulation()
                channel.set_instrument(event.instrument)
            if hasattr(channel, "set_duty_cycle"):
                channel.set_duty_cycle(event.duty_cycle)
            channel.set_volume(event.volume)
            if event.decay is not None or not event.instrument:
                channel.set_decay(event.decay)
            channel.set_frequency(event.frequency)
            if event.slide_frequency > 0 and hasattr(channel, "set_pitch_slide"):
                channel.set_pitch_slide(
                    event.slide_frequency, event.duration_samples / self.sample_rate
                )
            if (event.vibrato_depth > 0 or event.vibrato_rate > 0) and hasattr(
                channel, "set_vibrato"
            ):
                channel.set_vibrato(event.vibrato_depth, event.vibrato_rate, event.vibrato_delay)
        elif event.kind == "note_off":
            channel.note_off()
        elif event.kind == "noise_on":
            channel.set_period(event.period)
            channel.set_mode(event.mode)
            channel.set_volume(event.volume)
            channel.set_decay(event.decay)
            channel.trigger(duration=event.duration_samples / self.sample_rate)
        elif event.kind == "dmc_on":
            channel.set_volume(event.volume)
            channel.trigger(
                sample_id=event.sample_id,
                duration=event.duration_samples / self.sample_rate,
            )


@dataclass
class SFXStep:
    """Relative-time step inside a preset sound effect."""
    time_offset: float  # seconds from trigger time
    channel: str
    kind: str  # "note_on", "note_off", "noise_on", "sfx_sweep"
    frequency: float = 0.0
    volume: Optional[float] = None
    duty_cycle: Optional[float] = None
    period: Optional[int] = None
    mode: Optional[str] = None
    duration: Optional[float] = None
    decay: Optional[float] = None
    sweep_period: int = 0
    sweep_negate: bool = False
    sweep_shift: int = 0


class SFXScheduler:
    """Sample-accurate, race-free scheduler for live preset sound effects.

    Saves each touched channel's true user baseline once before any effect
    modifies it, cancels superseded events on the same channel when re-triggered,
    and restores the original baseline only once no SFX remain pending for that
    channel.
    """

    def __init__(self, sample_rate: int):
        self.sample_rate = sample_rate
        self.events: List[ScheduledEvent] = []
        self._saved_state: Dict[str, dict] = {}

    @property
    def has_pending(self) -> bool:
        return bool(self.events)

    def clear(self, channels=None):
        """Drop all pending SFX events and optionally restore saved baselines."""
        self.events.clear()
        if channels is not None:
            for ch_name in list(self._saved_state.keys()):
                self._restore_channel(ch_name, channels)
        else:
            self._saved_state.clear()

    def schedule(self, steps: List[SFXStep], now_sample: int, channels):
        """Schedule a list of relative ``SFXStep`` items starting at ``now_sample``."""
        if not steps:
            return

        touched = {s.channel for s in steps}

        # Snapshot true pre-SFX user settings once per channel.
        for ch_name in touched:
            if ch_name not in self._saved_state:
                ch = channels.get_channel(ch_name)
                if ch is not None:
                    self._saved_state[ch_name] = {
                        "volume": ch.volume,
                        "duty_cycle": getattr(ch, "duty_cycle", 0.5),
                        "mode": getattr(ch, "mode", "random"),
                        "period": getattr(ch, "period", 8),
                    }

        # Cancel any prior pending SFX events for the same channels so overlapping
        # triggers never interleave or restore stale settings mid-effect.
        self.events = [e for e in self.events if e.channel not in touched]

        max_sample_by_channel: Dict[str, int] = {}
        sr = self.sample_rate
        for step in steps:
            at = now_sample + int(round(step.time_offset * sr))
            dur_samples = (
                max(1, int(round(step.duration * sr)))
                if step.duration is not None
                else 0
            )
            ev = ScheduledEvent(
                sample=at,
                channel=step.channel,
                kind=step.kind,
                frequency=step.frequency,
                volume=step.volume if step.volume is not None else -1.0,
                duty_cycle=step.duty_cycle if step.duty_cycle is not None else -1.0,
                period=step.period if step.period is not None else -1,
                mode=step.mode or "",
                duration_samples=dur_samples,
                decay=step.decay,
                sweep_period=step.sweep_period,
                sweep_negate=step.sweep_negate,
                sweep_shift=step.sweep_shift,
            )
            self.events.append(ev)
            end_at = at + dur_samples if step.kind == "noise_on" else at
            prev_max = max_sample_by_channel.get(step.channel, at)
            max_sample_by_channel[step.channel] = max(prev_max, end_at)

        restore_tail = int(round(0.01 * sr))
        for ch_name, end_sample in max_sample_by_channel.items():
            # Restore user baseline after the release envelope finishes.
            self.events.append(ScheduledEvent(
                sample=end_sample + restore_tail,
                channel=ch_name,
                kind="sfx_restore",
            ))

        self.events.sort(key=lambda e: (e.sample, _KIND_ORDER.get(e.kind, 1)))

    def peek_next_sample(self) -> Optional[int]:
        return self.events[0].sample if self.events else None

    def apply_due(self, sample_pos: int, channels):
        while self.events and self.events[0].sample <= sample_pos:
            ev = self.events.pop(0)
            self._apply(ev, channels)

    def _restore_channel(self, channel_name: str, channels):
        saved = self._saved_state.pop(channel_name, None)
        ch = channels.get_channel(channel_name)
        if saved is None or ch is None:
            return
        if hasattr(ch, "sweep"):
            ch.sweep.reset()
        ch.set_decay(None)
        ch.set_volume(saved["volume"])
        if hasattr(ch, "set_duty_cycle"):
            ch.set_duty_cycle(saved["duty_cycle"])
        if hasattr(ch, "set_mode"):
            ch.set_mode(saved["mode"])
        if hasattr(ch, "set_period"):
            ch.set_period(saved["period"])

    def _apply(self, event: ScheduledEvent, channels):
        ch = channels.get_channel(event.channel)
        if ch is None:
            return

        if event.kind == "note_on":
            if hasattr(ch, "sweep"):
                ch.sweep.reset()
            if event.duty_cycle >= 0 and hasattr(ch, "set_duty_cycle"):
                ch.set_duty_cycle(event.duty_cycle)
            if event.volume >= 0:
                ch.set_volume(event.volume)
            ch.set_decay(event.decay)
            ch.set_frequency(event.frequency)
        elif event.kind == "sfx_sweep":
            if hasattr(ch, "configure_sweep"):
                ch.configure_sweep(
                    enabled=True,
                    period=event.sweep_period,
                    negate=event.sweep_negate,
                    shift=event.sweep_shift,
                )
        elif event.kind == "note_off":
            if hasattr(ch, "sweep"):
                ch.sweep.reset()
            ch.note_off()
        elif event.kind == "noise_on":
            if event.mode and hasattr(ch, "set_mode"):
                ch.set_mode(event.mode)
            if event.period >= 0 and hasattr(ch, "set_period"):
                ch.set_period(event.period)
            if event.volume >= 0:
                ch.set_volume(event.volume)
            ch.set_decay(event.decay)
            dur = event.duration_samples / self.sample_rate if event.duration_samples > 0 else None
            ch.trigger(duration=dur)
        elif event.kind == "sfx_restore":
            self._restore_channel(event.channel, channels)
