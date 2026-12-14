"""Beat-aware now-playing strip and clickable timeline."""

from rich.text import Text
from textual import events
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Label

from ...music.player import MusicPlayer


def _clock(seconds: float) -> str:
    minutes, seconds_int = divmod(int(seconds), 60)
    return f"{minutes:02}:{seconds_int:02}"


class ModeLine(Label):
    class Select(Message):
        def __init__(self, mode: str):
            super().__init__()
            self.mode = mode

    def __init__(self):
        super().__init__("", id="mode-line", markup=False)
        self._targets: dict[str, range] = {}

    def update_modes(self, performing: bool, accent: str, details: str, recording: bool) -> None:
        line = Text("N E S A U D I O   ", style="bold", no_wrap=True)
        for name, selected in (("LISTEN", not performing), ("PERFORM", performing), ("COMPOSE", False)):
            start = len(line)
            line.append(f" {name} ", f"reverse {accent}" if selected else "dim")
            self._targets[name] = range(start, len(line))
        line.append(" " + details)
        if recording:
            line.append(" ● REC", "red bold")
        self.update(line)

    def on_click(self, event: events.Click) -> None:
        offset = event.get_content_offset(self)
        if offset:
            for mode, target in self._targets.items():
                if offset.x in target:
                    self.post_message(self.Select(mode))


class Transport(Widget):
    class Seek(Message):
        def __init__(self, seconds: float):
            super().__init__()
            self.seconds = seconds

    def __init__(self):
        super().__init__()
        self._text = Text()
        self._duration = 0.0
        self._bar_width = 0
        self._sections: list[tuple[range, float]] = []

    def render(self) -> Text:
        return self._text

    def on_click(self, event: events.Click) -> None:
        if event.y == 2 and self._duration and self._bar_width:
            frac = (event.x - 6) / max(1, self._bar_width - 1)
            self.post_message(self.Seek(self._duration * max(0, min(1, frac))))
        elif event.y == 3:
            for columns, time in self._sections:
                if event.x in columns:
                    self.post_message(self.Seek(time))

    def update_player(self, player: MusicPlayer, library_size: int, loop: bool,
                      marker: float | None, accent: str) -> None:
        width = max(24, self.size.width)
        text = Text(no_wrap=True, overflow="ellipsis")
        engine = player.audio_engine
        song = player.current_song
        self._sections.clear()
        self._duration = player.get_duration()
        if song is None:
            text.append("READY  /  Your keyboard is an instrument\n", f"bold {accent}")
            text.append(f"B   Browse {library_size} cartridges     I   Compose\n")
            text.append("1-5 Select voice    Ctrl+D Design sound", "dim")
        else:
            current = player.get_current_time()
            state = "Ⅱ" if player.is_paused() else "▶" if player.is_playing() else "■"
            text.append(f"{state}  {song.title}", f"bold {accent}")
            if len(song.composer) + len(song.title) + 7 <= width:
                text.append(f"  /  {song.composer}", "dim")
            text.append("\n")
            if player.native:
                text.append(f"{song.genre}   Track {player.native.track}/{player.native.count}   Ctrl+Up/Down")
            else:
                try:
                    beats, unit = map(int, song.time_signature.split("/"))
                    if beats < 1 or unit < 1:
                        raise ValueError
                except ValueError:
                    beats, unit = 4, 4
                pos = current * song.tempo / 60 * unit / 4
                bar, beat = divmod(int(pos), beats)
                for i in range(min(8, beats)):
                    text.append("● " if i == beat else "· ", accent if i == beat else "dim")
                text.append(f"{bar+1:02}.{beat+1}   {song.tempo:g} BPM   {song.time_signature}")
                section = next((s for t, s in reversed(song.sections) if t <= current), "")
                text.append(f"   {section.upper()}", "bold")
            text.append("\n")
            practice = engine.get_practice_loop()
            if practice:
                badge = f"  A {practice[0]:.1f} B {practice[1]:.1f}"
            elif marker is not None:
                badge = f"  A {marker:.1f}"
            else:
                badge = "  LOOP" if loop else ""
            self._bar_width = max(6, width - 13 - len(badge))
            index = min(self._bar_width - 1, round(player.get_progress() * (self._bar_width - 1)))
            text.append(_clock(current) + " ")
            text.append("━" * index + "◆", accent)
            text.append("─" * (self._bar_width - index - 1), "dim")
            text.append(" " + _clock(self._duration))
            text.append(badge, "bold yellow")
            if self.size.height > 3 and song.sections:
                text.append("\n")
                current_section = max((i for i, (t, _) in enumerate(song.sections) if t <= current),
                                      default=0)
                first = max(0, current_section - 1)
                cursor = 0
                for i, (time, label) in enumerate(song.sections[first:first + 7], first):
                    if cursor:
                        text.append(" ─ ", "dim")
                        cursor += 3
                    name = label.upper()
                    text.append(name, f"reverse {accent}" if i == current_section else "dim")
                    self._sections.append((range(cursor, cursor + len(name)), time))
                    cursor += len(name)
        if self._text != text:
            self._text = text
            self.refresh()
