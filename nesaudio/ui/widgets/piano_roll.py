"""
Scrolling multi-channel Piano Roll widget synced to .nau playback or live play.
"""

from collections import deque
import math
from typing import Deque, Dict, Optional, Tuple

from rich.text import Text
from textual import events
from textual.message import Message
from textual.widget import Widget

from ...music.parser import Song
from ...music.pitch import SEMITONE_TO_NOTE

_DEFAULT_CHANNEL_STYLES: Dict[str, str] = {
    "pulse1": "bright_cyan",
    "pulse2": "bright_green",
    "triangle": "yellow",
    "noise": "magenta",
    "dmc": "bright_red",
}

# Display range MIDI 36 (C2) .. MIDI 84 (C6)
_MIDI_MIN = 36
_MIDI_MAX = 84


def _freq_to_midi(freq: float) -> Optional[int]:
    if freq <= 0.0:
        return None
    return int(round(69.0 + 12.0 * math.log2(freq / 440.0)))


class PianoRollWidget(Widget):
    """Live scrolling multi-channel note roll."""

    class Point(Message):
        def __init__(self, seconds: float, pitch: str, edit: bool):
            super().__init__()
            self.seconds, self.pitch, self.edit = seconds, pitch, edit

    def __init__(self, window_seconds: float = 3.5, **kwargs):
        super().__init__(**kwargs)
        self.window_seconds = window_seconds
        self.song: Optional[Song] = None
        self.song_time: float = 0.0
        self.is_song_active: bool = False
        self.crt = False
        self.low, self.high = _MIDI_MIN, _MIDI_MAX
        self.channel_styles: Dict[str, str] = dict(_DEFAULT_CHANNEL_STYLES)
        # Scrolling live-play trail: deque of dict[channel_name -> midi_or_drum]
        self._live_history: Deque[Dict[str, int]] = deque(maxlen=120)

    def set_theme_styles(self, channel_styles: Dict[str, str]) -> None:
        self.channel_styles = dict(channel_styles)
        self.refresh()

    def set_song(self, song: Optional[Song]) -> None:
        self.song = song
        pitches = [
            round(69 + 12 * math.log2(n.frequency / 440))
            for ch in song.channels.values() for n in ch.notes if n.frequency > 0
        ] if song else []
        self.low = min([_MIDI_MIN, *pitches])
        self.high = max([_MIDI_MAX, *pitches])
        self.refresh()

    @staticmethod
    def _pitch(midi: int) -> str:
        return f"{SEMITONE_TO_NOTE[midi % 12]}{midi // 12 - 1}"

    def on_click(self, event: events.Click) -> None:
        if not self.song or not self.is_song_active:
            return
        grid = max(4, self.size.width - 5)
        seconds = self.song_time + (event.x - 5 - min(3, grid - 1)) * self.window_seconds / grid
        r = min(1.0, max(0, event.y) / max(1, self.size.height - 3))
        midi = round(self.high - r * (self.high - self.low))
        self.post_message(self.Point(max(0, min(self.song.duration, seconds)), self._pitch(midi),
                                     event.shift or event.button == 3 or event.chain >= 2))

    def update_state(self, song_time: float, is_song_active: bool,
                     live_states: Dict[str, dict]) -> None:
        self.song_time = song_time
        self.is_song_active = is_song_active
        if not is_song_active:
            frame: Dict[str, int] = {}
            for cname in ("pulse1", "pulse2", "triangle"):
                st = live_states.get(cname)
                if st and st.get("active") and st.get("frequency", 0.0) > 0.0:
                    midi = _freq_to_midi(st["frequency"])
                    if midi is not None:
                        frame[cname] = midi
            if live_states.get("noise", {}).get("active"):
                frame["noise"] = _MIDI_MIN
            if live_states.get("dmc", {}).get("active"):
                frame["dmc"] = _MIDI_MIN
            self._live_history.append(frame)
        self.refresh()

    def render(self) -> Text:
        width = max(12, self.size.width)
        height = max(3, self.size.height - 1)
        label_w = 5
        grid_w = max(4, width - label_w)

        # Each row covers a band of MIDI notes from high (top) to low (bottom).
        cells: list[list[Tuple[str, str]]] = [
            [(" ", "") for _ in range(grid_w)] for _ in range(height)
        ]

        def midi_to_row(midi: int) -> int:
            clamped = max(self.low, min(self.high, midi))
            frac = (clamped - self.low) / float(self.high - self.low)
            return round((1 - frac) * (height - 2))

        playhead_col = min(3, grid_w - 1)
        if self.is_song_active and self.song is not None:
            t0 = self.song_time - (playhead_col / grid_w) * self.window_seconds
            t1 = t0 + self.window_seconds

            for row in range(height):
                cells[row][playhead_col] = ("│", "dim white")

            for cname in ("triangle", "pulse2", "pulse1"):
                ch_data = self.song.channels.get(cname)
                if not ch_data or not ch_data.enabled:
                    continue
                style = self.channel_styles.get(cname, "cyan")
                for note in ch_data.notes:
                    n_end = note.time + note.duration
                    if n_end < t0 or note.time > t1 or note.frequency <= 0.0:
                        continue
                    midi = _freq_to_midi(note.frequency)
                    if midi is None:
                        continue
                    r = midi_to_row(midi)
                    c_start = max(0, int(((note.time - t0) / self.window_seconds) * grid_w))
                    c_end = min(grid_w, max(c_start + 1, int(((n_end - t0) / self.window_seconds) * grid_w)))
                    for c in range(c_start, c_end):
                        ch_char = "█" if c == playhead_col else "━"
                        cells[r][c] = (ch_char, f"{style} bold" if c == playhead_col else style)

            # Plot noise & DMC hits along the bottom drum lane.
            drum_row = height - 1
            noise_ch = self.song.channels.get("noise")
            if noise_ch and noise_ch.enabled:
                n_style = self.channel_styles.get("noise", "magenta")
                for nn in noise_ch.noise_notes:
                    if nn.time < t0 or nn.time > t1:
                        continue
                    c = max(0, min(grid_w - 1, int(((nn.time - t0) / self.window_seconds) * grid_w)))
                    cells[drum_row][c] = ("◆", n_style)
            dmc_ch = self.song.channels.get("dmc")
            if dmc_ch and dmc_ch.enabled:
                d_style = self.channel_styles.get("dmc", "bright_red")
                for ds in dmc_ch.dmc_samples:
                    if ds.time < t0 or ds.time > t1:
                        continue
                    c = max(0, min(grid_w - 1, int(((ds.time - t0) / self.window_seconds) * grid_w)))
                    cells[drum_row][c] = ("●", d_style)
        else:
            # Live trail: newest frame on the right, scrolling left.
            hist = list(self._live_history)[-grid_w:]
            offset = grid_w - len(hist)
            for idx, frame in enumerate(hist):
                col = offset + idx
                for cname, midi in frame.items():
                    r = height - 1 if cname in ("noise", "dmc") else midi_to_row(midi)
                    ch_char = "◆" if cname in ("noise", "dmc") else "█"
                    cells[r][col] = (ch_char, self.channel_styles.get(cname, "cyan"))

        text = Text()
        for r in range(height):
            midi_here = round(self.high - r / (height - 2) * (self.high - self.low))
            if r == height - 1:
                lbl = "DRUM "
            else:
                lbl = f"{self._pitch(midi_here):5s}" if r % 2 == 0 else "     "
            text.append(lbl[:label_w], style="dim")
            for ch_char, style in cells[r]:
                text.append(ch_char, style=f"{style} dim" if self.crt and r % 2 else style)
            text.append("\n")

        legend = "Click: seek   Shift+click: edit selected channel" if self.is_song_active else "Live trail"
        text.append(legend[:width], style="dim")
        return text
