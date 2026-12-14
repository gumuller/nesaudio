"""Five-track pattern editor with a reusable order list and score preview."""

from copy import deepcopy
from pathlib import Path
from typing import Optional

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Label

from ...audio.drums import DRUMS
from ...audio.engine import AudioEngine
from ...music.export import new_song_path, write_nau
from ...music.instruments import PRESETS, Instrument
from ...music.parser import NAUParser, Song
from ...music.pitch import hz_to_pitch, pitch_to_hz, transpose
from ...music.tracker import EFFECTS, STEPS, TRACKS, unpack_cell
from .studio import InstrumentScreen

_STARTER = {
    "pulse1": "C5 . D#5 . G5 . D#5 F5 G5 . A#5 . C6 . G5 .",
    "pulse2": "C4 . . . D#4 . . . G4 . . . A#4 . G4 .",
    "triangle": "C3 . C3 G3 C3 . D#3 . A#2 . A#2 F3 C3 . G3 .",
    "noise": "12 . 2 . 6 . 2 . 12 . 2 12 6 . 2 2",
    "dmc": "kick . . . snare . . . kick . . . snare . . .",
}
_DEFAULTS = ("C5", "E4", "C3", "6", "kick")
_COLORS = ("bright_cyan", "bright_green", "yellow", "magenta", "bright_red")


def _rows(pattern: dict) -> list[list[str]]:
    return [pattern[name].split() if name in pattern else ["."] * STEPS for name in TRACKS]


class _PatternGridWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.grid: list[list[str]] = []
        self.cursor_row = 0
        self.cursor_col = 0
        self.playhead = -1

    def render(self) -> Text:
        text = Text("TRACK     ", style="bold")
        for step in range(STEPS):
            style = "reverse green" if step == self.playhead else "yellow" if step % 4 == 0 else "dim"
            text.append(f"{step + 1:^4d}", style=style)
        for r, row in enumerate(self.grid):
            text.append(f"\n{TRACKS[r].upper():10}", _COLORS[r])
            for c, cell in enumerate(row):
                value, patch, fx = unpack_cell(cell)
                glyph = value if value != "." else "·"
                mark = "*" if fx else "+" if patch else " "
                style = _COLORS[r] if value != "." else "dim"
                if c == self.playhead:
                    style += " underline"
                if r == self.cursor_row and c == self.cursor_col:
                    style = "bold white reverse"
                text.append(f"{glyph[:3]:>3}{mark}", style=style)
        return text

    async def on_click(self, event: events.Click) -> None:
        r, c = event.y - 1, (event.x - 10) // 4
        if 0 <= r < len(TRACKS) and 0 <= c < STEPS:
            self.cursor_row, self.cursor_col = r, c
            await self.screen.run_action("toggle_step")


class StepSequencerScreen(ModalScreen[Optional[Path]]):
    """Each order position references a named pattern; copies are independent."""

    CSS = """
    StepSequencerScreen { align: center middle; }
    StepSequencerScreen #seq-dialog {
        width: 82; max-width: 100%; height: auto; max-height: 100%;
        border: thick $accent; background: $surface; padding: 0 1;
    }
    StepSequencerScreen Label { width: 100%; }
    StepSequencerScreen #seq-title { color: $accent; text-style: bold; }
    StepSequencerScreen #seq-grid { height: 6; margin: 1 0; }
    StepSequencerScreen #seq-hint { color: $text-muted; }
    """
    BINDINGS = [
        ("up", "move(-1,0)"), ("down", "move(1,0)"),
        ("left", "move(0,-1)"), ("right", "move(0,1)"),
        ("space,enter", "toggle_step"), ("backspace,delete", "clear_step"),
        ("right_square_bracket,equals_sign", "adjust(1)"),
        ("left_square_bracket,minus", "adjust(-1)"),
        ("c", "clear_all"), ("h", "hold"), ("comma", "tempo(-10)"),
        ("full_stop", "tempo(10)"), ("p", "toggle_preview"),
        ("pageup", "bar(-1)"), ("pagedown", "bar(1)"),
        ("ctrl+n", "insert('new')"), ("ctrl+d", "insert('copy')"),
        ("ctrl+r", "insert('repeat')"), ("ctrl+x", "remove_bar"),
        ("tab", "instrument"), ("e", "effect"), ("d", "design"),
        ("l", "loop_point"), ("s", "export_nau"), ("escape,q", "close"),
    ]

    def __init__(self, audio_engine: Optional[AudioEngine] = None,
                 output_dir: Optional[Path] = None, song: Song | None = None):
        super().__init__()
        self.audio_engine = audio_engine
        self.output_dir = output_dir or Path("music")
        source = song if song and song.tracker else None
        tracker = source.tracker if source else None
        self.tempo = source.tempo if source else 140
        self.title_text = source.title if source else "Sequencer Pattern"
        self.composer = source.composer if source else "NESAUDIO Sequencer"
        self.genre = source.genre if source else "Tracker"
        self.clock_region = source.region if source else "ntsc"
        self.patches = dict(source.instruments if source else PRESETS)
        self.patterns = ({k: _rows(v) for k, v in tracker["patterns"].items()}
                         if tracker else {"P01": _rows(_STARTER)})
        self.order = list(tracker["order"]) if tracker else ["P01"]
        self.bar_index = 0
        self.loop_bar = round((source.loop_start or 0) * self.tempo / 240) if source else 0
        self.previewing = False
        self.grid_widget = _PatternGridWidget(id="seq-grid")
        self.grid_widget.grid = self.grid

    @property
    def grid(self) -> list[list[str]]:
        return self.patterns[self.order[self.bar_index]]

    @property
    def cell(self) -> str:
        return self.grid[self.grid_widget.cursor_row][self.grid_widget.cursor_col]

    def compose(self) -> ComposeResult:
        with Vertical(id="seq-dialog"):
            yield Label("", id="seq-title", markup=False)
            yield Label("", id="seq-order", markup=False)
            yield self.grid_widget
            yield Label("", id="seq-cell", markup=False)
            yield Label("Ready", id="seq-status", markup=False)
            yield Label(
                "Arrows Move   Space Toggle   -/+ Pitch or drum   H Hold   C Clear bar\n"
                "Tab Patch   E Effect   D Design   ,/. Tempo   L Loop from here\n"
                "PgUp/Dn Bar   Ctrl+N New   Ctrl+D Copy   Ctrl+R Link   Ctrl+X Remove\n"
                "P Play   S Save copy & play   Esc Cancel", id="seq-hint", markup=False
            )

    def on_mount(self) -> None:
        self._update_header()
        self.set_interval(1 / 30, self._tick)

    def _tick(self) -> None:
        step = -1
        if self.previewing and self.audio_engine and self.app.screen is self:
            index = int(self.audio_engine.get_song_time() * self.tempo / 15)
            if index // STEPS == self.bar_index:
                step = index % STEPS
        if step != self.grid_widget.playhead:
            self.grid_widget.playhead = step
            self.grid_widget.refresh()

    def _update_header(self, status: str = "") -> None:
        if not self.is_mounted:
            return
        play = "PLAY" if self.previewing else "EDIT"
        self.query_one("#seq-title", Label).update(
            f"COMPOSE / {play}    {self.tempo:g} BPM    Bar {self.bar_index+1}/{len(self.order)}"
            f"    Loop: {self.loop_bar+1}"
        )
        start = max(0, self.bar_index - 2)
        labels = [f"[{name}]" if i == self.bar_index else name
                  for i, name in enumerate(self.order) if start <= i < start + 7]
        self.query_one("#seq-order", Label).update("ORDER   " + " / ".join(labels))
        value, patch, fx = unpack_cell(self.cell)
        self.query_one("#seq-cell", Label).update(
            f"{TRACKS[self.grid_widget.cursor_row].upper()}   Step {self.grid_widget.cursor_col+1:02d}"
            f"   {value}    Patch: {patch or 'plain'}    FX: {fx or 'none'}"
        )
        if status:
            self.query_one("#seq-status", Label).update(status)
        self.grid_widget.grid = self.grid
        self.grid_widget.refresh()

    def _data(self) -> dict:
        patterns = {key: dict(zip(TRACKS, (" ".join(row) for row in rows)))
                    for key, rows in self.patterns.items()}
        return {
            "title": self.title_text, "composer": self.composer, "genre": self.genre,
            "tempo": self.tempo, "region": self.clock_region, "loop_start_beat": 4 * self.loop_bar,
            "instruments": {k: p.to_dict() for k, p in self.patches.items() if PRESETS.get(k) != p},
            "tracker": {"order": self.order.copy(), "patterns": patterns},
        }

    def build_song(self, title: str | None = None) -> Song:
        data = self._data()
        if title:
            data["title"] = title
        return NAUParser().parse_data(data)

    def export_to_file(self, dest: Optional[Path] = None) -> Path:
        return write_nau(dest or new_song_path(self.output_dir, "pattern"), self._data())

    def _changed(self, message: str = "") -> None:
        if self.previewing and self.audio_engine:
            pos = self.audio_engine.get_song_time()
            song = self.build_song()
            self.audio_engine.load_song(song)
            self.audio_engine.play_song(loop=True)
            if pos < song.duration:
                self.audio_engine.seek_song(pos)
        self._update_header(message)

    def _put(self, cell: str) -> None:
        self.grid[self.grid_widget.cursor_row][self.grid_widget.cursor_col] = cell
        self._changed()

    def action_move(self, dr: int, dc: int) -> None:
        grid = self.grid_widget
        grid.cursor_row = (grid.cursor_row + dr) % len(TRACKS)
        grid.cursor_col = (grid.cursor_col + dc) % STEPS
        self._update_header()

    def action_toggle_step(self) -> None:
        self._put(_DEFAULTS[self.grid_widget.cursor_row] if self.cell == "." else ".")

    def action_adjust(self, delta: int) -> None:
        row = self.grid_widget.cursor_row
        if self.cell in (".", "-"):
            self._put(_DEFAULTS[row])
            return
        value, patch, fx = unpack_cell(self.cell)
        if row == 4:
            value = DRUMS[(DRUMS.index(value) + delta) % len(DRUMS)]
        elif row == 3:
            value = str(max(0, min(15, int(value) - delta)))
        else:
            pitch = transpose(value, delta)
            value = hz_to_pitch(max(pitch_to_hz("C1"), min(pitch_to_hz("C8"), pitch_to_hz(pitch))))
        self._put(f"{value}:{patch}:{fx}".rstrip(":"))

    def action_instrument(self) -> None:
        if self.grid_widget.cursor_row < 3 and self.cell not in (".", "-"):
            value, patch, fx = unpack_cell(self.cell)
            names = ["", *self.patches]
            patch = names[(names.index(patch) + 1) % len(names)]
            self._put(f"{value}:{patch}:{fx}".rstrip(":"))

    def action_effect(self) -> None:
        if self.cell not in (".", "-"):
            value, patch, fx = unpack_cell(self.cell)
            effects = EFFECTS if self.grid_widget.cursor_row < 3 else EFFECTS[:3]
            fx = effects[(effects.index(fx) + 1) % len(effects)]
            self._put(f"{value}:{patch}:{fx}".rstrip(":"))

    def action_design(self) -> None:
        if not self.audio_engine or self.grid_widget.cursor_row >= 3:
            return
        value, patch, fx = unpack_cell(self.cell)
        if value in (".", "-"):
            value = _DEFAULTS[self.grid_widget.cursor_row]

        def done(instrument: Instrument | None) -> None:
            if self.audio_engine:
                self.audio_engine.stop_song()
            if instrument:
                self.patches["custom"] = instrument
                self._put(f"{value}:custom:{fx}".rstrip(":"))
            else:
                self._changed()

        self.app.push_screen(InstrumentScreen(self.audio_engine, self.patches.get(patch)), done)

    def action_hold(self) -> None:
        self._put("-")

    def action_clear_step(self) -> None:
        self._put(".")

    def action_clear_all(self) -> None:
        self.patterns[self.order[self.bar_index]] = _rows({})
        self._changed("Pattern cleared")

    def action_tempo(self, delta: int) -> None:
        self.tempo = max(40, min(300, self.tempo + delta))
        self._changed()

    def action_bar(self, delta: int) -> None:
        self.bar_index = (self.bar_index + delta) % len(self.order)
        self._update_header()

    def action_insert(self, kind: str) -> None:
        name = self.order[self.bar_index]
        if kind != "repeat":
            key = 1
            while f"P{key:02d}" in self.patterns:
                key += 1
            name = f"P{key:02d}"
            self.patterns[name] = deepcopy(self.grid) if kind == "copy" else _rows({})
        if self.bar_index < self.loop_bar:
            self.loop_bar += 1
        self.bar_index += 1
        self.order.insert(self.bar_index, name)
        self._changed("Linked: edits affect each repetition" if kind == "repeat" else "New pattern")

    def action_remove_bar(self) -> None:
        if len(self.order) == 1:
            return
        name = self.order.pop(self.bar_index)
        if name not in self.order:
            del self.patterns[name]
        if self.bar_index < self.loop_bar or self.loop_bar >= len(self.order):
            self.loop_bar -= 1
        self.bar_index = min(self.bar_index, len(self.order) - 1)
        self._changed("Bar removed")

    def action_loop_point(self) -> None:
        self.loop_bar = self.bar_index
        self._changed("Loop point set")

    def action_toggle_preview(self) -> None:
        if not self.audio_engine:
            return
        self.audio_engine.stop_song()
        self.previewing = not self.previewing
        if self.previewing:
            self.audio_engine.load_song(self.build_song())
            self.audio_engine.play_song(loop=True)
            self.audio_engine.seek_song(self.bar_index * 240 / self.tempo)
        self._update_header("Preview on" if self.previewing else "Preview stopped")

    def action_export_nau(self) -> None:
        try:
            saved = self.export_to_file()
        except (OSError, ValueError) as exc:
            self._update_header(f"Could not save: {exc}")
            return
        if self.audio_engine:
            self.audio_engine.stop_song()
        self.dismiss(saved)

    def action_close(self) -> None:
        if self.audio_engine:
            self.audio_engine.stop_song()
        self.dismiss(None)
