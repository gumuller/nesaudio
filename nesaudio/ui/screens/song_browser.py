"""
Modal song browser screen for loading .nau files inside the TUI.
"""

from pathlib import Path
from typing import List, Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from ...music.library import list_songs
from ...music.parser import NAUParser


class SongBrowserScreen(ModalScreen[Optional[Path]]):
    """Modal picker listing discovered .nau songs."""

    CSS = """
    SongBrowserScreen {
        align: center middle;
    }

    #song-dialog {
        width: 72;
        max-width: 90%;
        height: 22;
        max-height: 85%;
        border: thick cyan;
        background: $surface;
        padding: 1 2;
    }

    #song-dialog-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #song-list {
        height: 1fr;
    }

    #song-dialog-hint {
        color: $text-muted;
        margin-top: 1;
    }
    """

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("q", "cancel", "Cancel"),
    ]

    def __init__(self, songs: Optional[List[Path]] = None):
        super().__init__()
        self._songs = songs if songs is not None else list_songs()

    def compose(self) -> ComposeResult:
        parser = NAUParser()
        options: List[Option] = []
        for idx, path in enumerate(self._songs):
            try:
                song = parser.parse(str(path))
                label = f"{song.title} — {song.composer} ({song.duration:.1f}s) [{path.name}]"
            except Exception:
                label = f"{path.name} [parse error]"
            options.append(Option(Text(label), id=str(idx)))

        with Vertical(id="song-dialog"):
            yield Label(f"🎵 SELECT SONG ({len(self._songs)} available)", id="song-dialog-title")
            if options:
                yield OptionList(*options, id="song-list")
            else:
                yield Label("No .nau files found in music/ directory.", id="song-empty")
            yield Label("Enter: Load & Play   Esc: Cancel", id="song-dialog-hint")

    def on_mount(self) -> None:
        if self._songs:
            option_list = self.query_one("#song-list", OptionList)
            option_list.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id is not None:
            idx = int(event.option.id)
            if 0 <= idx < len(self._songs):
                self.dismiss(self._songs[idx])
                return
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)
