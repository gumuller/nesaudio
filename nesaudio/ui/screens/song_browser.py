"""Cartridge shelf. Navigation never waits for the full song library to parse."""

import asyncio
from dataclasses import dataclass
from functools import lru_cache
from hashlib import blake2s
from pathlib import Path
from typing import Callable

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList
from textual.widgets.option_list import Option

from ...music.library import list_songs
from ...music.native import NATIVE_EXTENSIONS
from ...music.parser import NAUParser
from ..preferences import Preferences


@dataclass(frozen=True)
class _Card:
    title: str
    artist: str
    genre: str
    detail: str


@lru_cache(maxsize=256)
def _metadata(path: Path, modified: int, size: int) -> _Card:
    if path.suffix.lower() in NATIVE_EXTENSIONS:
        return _Card(path.stem, "Native driver", "NSF", "Ctrl+Up/Down: tracks")
    song = NAUParser().parse(str(path))
    genre = song.genre
    if not genre:
        if song.composer in ("NESAUDIO", "NES Metal"):
            genre = "Metal"
        elif path.stem.startswith(("bach_", "beethoven_", "mozart_")):
            genre = "Classical"
        elif song.composer == "Traditional":
            genre = "Folk"
        else:
            genre = "Chiptune"
    return _Card(song.title, song.composer, genre,
                 f"{song.duration:.1f}s / {song.tempo:g} BPM / {song.region.upper()}")


def _read_card(path: Path) -> _Card:
    try:
        stat = path.stat()
        return _metadata(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, TypeError, ValueError, OverflowError) as exc:
        return _Card(path.name, "Cannot load", "Invalid", str(exc))


def _cover(title: str) -> Text:
    """A stable, original mirror-symmetric pixel stamp for each cartridge."""
    seed = blake2s(title.encode(), digest_size=8).digest()
    colors = ("cyan", "bright_magenta", "bright_green", "yellow", "bright_blue")
    color = colors[seed[-1] % len(colors)]
    text = Text("  ┏━━━━━━━━━━━━━━━━━━┓\n", style=color)
    for byte in seed[:6]:
        half = "".join("██" if byte & (1 << i) else "  " for i in range(4))
        text.append(f"  ┃ {half}{half[::-1]} ┃\n")
    text.append("  ┗━━━━━ ▰▰▰▰▰▰ ━━━━━┛\n")
    return text


class _NewList(ModalScreen[str | None]):
    CSS = """
    _NewList { align: center middle; }
    _NewList Input { width: 42; }
    """
    BINDINGS = [("escape", "cancel")]

    def compose(self) -> ComposeResult:
        yield Input(placeholder="New playlist name", max_length=32)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class SongBrowserScreen(ModalScreen[Path | None]):
    CSS = """
    SongBrowserScreen { align: center middle; }
    #song-dialog {
        width: 100; max-width: 98%; height: 26; max-height: 98%;
        border: thick $accent; background: $surface; padding: 0 1;
    }
    #shelf { height: 1fr; margin: 1 0; }
    #song-dialog-title { color: $accent; text-style: bold; height: 1; }
    #song-card { width: 26; margin-right: 1; }
    #song-list { height: 1fr; width: 1fr; }
    #song-dialog-hint { color: $text-muted; }
    """
    BINDINGS = [
        ("escape,q", "cancel"), ("space", "preview"), ("f", "favorite"),
        ("v", "favorites"), ("c", "category"), ("a", "enqueue"),
        ("n", "new_list"), ("l", "playlist"), ("b", "all"),
    ]

    def __init__(self, songs: list[Path] | None = None, *,
                 preferences: Preferences | None = None,
                 preview: Callable[[Path | None], str] | None = None):
        super().__init__()
        self._songs = songs if songs is not None else list_songs(include_native=True)
        self.prefs = preferences or Preferences()
        self.preview = preview
        self._cards: dict[Path, _Card] = {}
        self.visible_songs = self._songs.copy()
        self.category = "All"
        self._list = OptionList(id="song-list")

    def compose(self) -> ComposeResult:
        with Vertical(id="song-dialog"):
            yield Label("", id="song-dialog-title", markup=False)
            with Horizontal(id="shelf"):
                yield Label("", id="song-card", markup=False)
                yield self._list
            yield Label("Enter Play   Space Preview   Esc Back", id="browser-status", markup=False)
            yield Label("F Star   V Favorites   C Genre   B All   A Add/remove   L Lists   N New",
                        id="song-dialog-hint", markup=False)

    def on_mount(self) -> None:
        self._refresh_shelf()
        self._list.focus()
        self._load_metadata()

    def _selected(self) -> Path | None:
        index = self._list.highlighted
        if index is not None and index < len(self.visible_songs):
            return self.visible_songs[index]
        return None

    def _label(self, path: Path) -> Text:
        card = self._cards.get(path)
        star = "★" if str(path) in self.prefs.favorites else " "
        queued = "+" if str(path) in self.prefs.queue else " "
        return Text(f"{star}{queued}  {card.title if card else path.stem}")

    def _details(self) -> None:
        path = self._selected()
        label = self.query_one("#song-card", Label)
        if not path:
            label.update("No tracks here yet.\nB: all tracks")
            return
        card = self._cards.get(path, _Card(path.stem, "", "", "Reading..."))
        art = _cover(path.stem)
        art.append(card.title + "\n", "bold white")
        art.append(card.artist + "\n", "dim")
        art.append(card.genre + "\n", "bold yellow")
        art.append(card.detail, "white")
        label.update(art)

    def _refresh_shelf(self) -> None:
        previous = self._selected()
        if self.category == "Favorites":
            self.visible_songs = [p for p in self._songs if str(p) in self.prefs.favorites]
        elif self.category == "Playlist":
            self.visible_songs = [Path(key) for key in self.prefs.queue if Path(key) in self._songs]
        elif self.category == "All":
            self.visible_songs = self._songs.copy()
        else:
            self.visible_songs = [p for p in self._songs if p in self._cards
                                  and self._cards[p].genre == self.category]
        self._list.clear_options()
        self._list.add_options([Option(self._label(p), id=str(i))
                                for i, p in enumerate(self.visible_songs)])
        if self.visible_songs:
            self._list.highlighted = self.visible_songs.index(previous) if previous in self.visible_songs else 0
        self.query_one("#song-dialog-title", Label).update(
            f"CARTRIDGES  /  {self.category} ({len(self.visible_songs)})"
            f"      List: {self.prefs.active} ({len(self.prefs.queue)})"
        )
        self._details()

    @work(exclusive=True)
    async def _load_metadata(self) -> None:
        for path in self._songs:
            card = await asyncio.to_thread(_read_card, path)
            if not self.is_mounted:
                return
            self._cards[path] = card
            if path in self.visible_songs:
                self._list.replace_option_prompt_at_index(self.visible_songs.index(path), self._label(path))
                if path == self._selected():
                    self._details()
            elif card.genre == self.category:
                self._refresh_shelf()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self._details()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id is not None:
            index = int(event.option.id)
            if index < len(self.visible_songs):
                self.dismiss(self.visible_songs[index])

    def action_preview(self) -> None:
        if self.preview and self._selected():
            message = self.preview(self._selected())
            self.query_one("#browser-status", Label).update(message)

    def action_favorite(self) -> None:
        path = self._selected()
        if path:
            self.prefs.favorites.symmetric_difference_update({str(path)})
            self._refresh_shelf()

    def action_enqueue(self) -> None:
        path = self._selected()
        if path:
            if str(path) in self.prefs.queue:
                self.prefs.queue.remove(str(path))
            else:
                self.prefs.queue.append(str(path))
            self._refresh_shelf()

    def action_all(self) -> None:
        self.category = "All"
        self._refresh_shelf()

    def action_favorites(self) -> None:
        self.category = "Favorites" if self.category != "Favorites" else "All"
        self._refresh_shelf()

    def action_category(self) -> None:
        genres = ["All", *sorted({item.genre for item in self._cards.values()})]
        i = genres.index(self.category) if self.category in genres else 0
        self.category = genres[(i + 1) % len(genres)]
        self._refresh_shelf()

    def action_new_list(self) -> None:
        def created(name: str | None) -> None:
            if name:
                self.prefs.playlists.setdefault(name, [])
                self.prefs.active = name
                self.action_all()
                self._list.focus()

        self.app.push_screen(_NewList(), created)

    def action_playlist(self) -> None:
        if self.category == "Playlist":
            names = list(self.prefs.playlists)
            self.prefs.active = names[(names.index(self.prefs.active) + 1) % len(names)]
        self.category = "Playlist"
        self._refresh_shelf()

    def action_cancel(self) -> None:
        self.dismiss(None)
