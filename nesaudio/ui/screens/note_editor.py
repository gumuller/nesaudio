"""Edit one event in the selected roll lane, always saving as a separate score."""

from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label

from ...audio.drums import DRUMS
from ...music.export import new_song_path, score_data, write_nau
from ...music.parser import Song
from ...music.pitch import hz_to_pitch, pitch_to_hz, transpose


class NoteEditor(ModalScreen[Path | None]):
    CSS = """
    NoteEditor { align: center middle; }
    NoteEditor Vertical {
        width: 64; max-width: 95%; height: auto; border: thick $accent;
        background: $surface; padding: 1 2;
    }
    NoteEditor Label { width: 100%; }
    """
    BINDINGS = [
        ("up", "pitch(1)"), ("down", "pitch(-1)"),
        ("left", "move(-1)"), ("right", "move(1)"),
        ("minus", "length(-1)"), ("equals_sign", "length(1)"),
        ("delete", "remove"), ("enter", "save"), ("escape", "cancel"),
    ]

    def __init__(self, song: Song, lane: str, seconds: float, pitch: str,
                 output_dir: Path = Path("music")):
        super().__init__()
        self.lane = lane
        self.output_dir = output_dir
        self.data = score_data(song)
        self.step = 15 / song.tempo
        self.removed = False
        ch = self.data["channels"].setdefault(lane, {})
        self._items = ch.setdefault("samples" if lane == "dmc" else "notes", [])
        self._kit = list(dict.fromkeys([*self.data["samples"], *DRUMS]))
        match = next((row for row in self._items
                      if row["time"] <= seconds < row["time"] + row["duration"]), None)
        if match is None:
            match = {"time": round(seconds / self.step) * self.step, "duration": self.step}
            if lane == "noise":
                match["period"] = 6
            elif lane == "dmc":
                match["sample_id"] = self._kit[0]
            else:
                match["pitch"] = pitch
            self._items.append(match)
        self.row = match

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(f"PIANO ROLL / {self.lane.upper()}")
            yield Label("", id="note-detail", markup=False)
            yield Label("Up/Down Pitch or drum   Left/Right Move   -/+ Length\n"
                        "Delete Remove   Enter Save copy   Esc Cancel")

    def on_mount(self) -> None:
        self._draw()

    def _draw(self) -> None:
        value = self.row.get("pitch", self.row.get("period", self.row.get("sample_id")))
        self.query_one("#note-detail", Label).update(
            "Remove this event on save" if self.removed else
            f"{value}   Start {self.row['time']:.3f}s   Length {self.row['duration']:.3f}s"
        )

    def action_pitch(self, delta: int) -> None:
        row = self.row
        if self.lane == "noise":
            row["period"] = max(0, min(15, row["period"] - delta))
        elif self.lane == "dmc":
            index = self._kit.index(row["sample_id"]) if row["sample_id"] in self._kit else 0
            row["sample_id"] = self._kit[(index + delta) % len(self._kit)]
        else:
            pitch = hz_to_pitch(pitch_to_hz(row["pitch"]))
            row["pitch"] = transpose(pitch if pitch != "REST" else "C4", delta)
        self._draw()

    def action_move(self, delta: int) -> None:
        self.row["time"] = max(0.0, self.row["time"] + self.step * delta)
        self._draw()

    def action_length(self, delta: int) -> None:
        self.row["duration"] = max(self.step / 4, self.row["duration"] + self.step * delta)
        self._draw()

    def action_remove(self) -> None:
        self.removed = not self.removed
        self._draw()

    def action_save(self) -> None:
        if self.removed:
            self._items.remove(self.row)
        else:
            self.data["duration"] = max(self.data["duration"], self.row["time"] + self.row["duration"])
        self._items.sort(key=lambda row: row["time"])
        try:
            path = write_nau(new_song_path(self.output_dir, "edit"), self.data)
        except (ValueError, OSError) as exc:
            if self.removed:
                self._items.append(self.row)
            self.query_one("#note-detail", Label).update(f"Save failed: {exc}")
            return
        self.dismiss(path)

    def action_cancel(self) -> None:
        self.dismiss(None)
