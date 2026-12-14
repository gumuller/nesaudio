"""
Virtual keyboard widget with live-play and song-playback auto-highlighting.
"""

from typing import Dict

from rich.text import Text
from textual.widget import Widget


class KeyboardWidget(Widget):
    """Visual piano keyboard that highlights both live keypresses and playing song notes."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.pressed_keys: set[str] = set()
        self.playback_keys: Dict[str, str] = {}  # key (upper) -> Rich style
        self.channel_mode: str = "pulse1"
        self.poly_mode: str = "mono"
        self.drum_names: tuple[str, ...] = ()

    def set_channel_mode(self, channel_name: str) -> None:
        if self.channel_mode != channel_name:
            self.channel_mode = channel_name
            self.refresh()

    def set_poly_mode(self, poly_mode: str) -> None:
        if self.poly_mode != poly_mode:
            self.poly_mode = poly_mode
            self.refresh()

    def set_playback_keys(self, key_styles: Dict[str, str]) -> None:
        normalized = {k.upper(): v for k, v in key_styles.items()}
        if normalized != self.playback_keys:
            self.playback_keys = normalized
            self.refresh()

    def _fmt_key(self, key: str) -> str:
        if key in self.pressed_keys:
            return f"[reverse bold]{key}[/reverse bold]"
        style = self.playback_keys.get(key)
        if style:
            return f"[reverse {style}]{key}[/reverse {style}]"
        return key

    def render(self) -> Text:
        """Render keyboard."""
        lines = []
        mode_tag = {"mono": "MONO", "poly": "POLY-3", "arp": "ARP 60Hz"}.get(
            self.poly_mode, self.poly_mode.upper()
        )
        compact = self.size.width < 78 or self.size.height < 4
        if self.channel_mode == "dmc":
            kits = " ".join(f"{key}:{sample}" for key, sample in zip("ASDFGHJKL", self.drum_names))
            return Text("DMC  /  DRUM PADS\n" + kits, "bold bright_red")
        if compact:
            lines.append(f"[bold]{self.channel_mode.upper()}[/bold]   {mode_tag}   Z/X Oct   V Mode")
        elif self.channel_mode == "noise":
            lines.append(
                f"[bold]Noise Periods 0–15[/bold] (A=0 high → P=15 low | C: RND/PER)  \\[{mode_tag}]"
            )
        else:
            lines.append(
                f"[bold]Piano Keys[/bold] (Z/X: Oct | C: Duty | V: {mode_tag} | M: Mute | N: Solo)"
            )

        # Black keys row
        black_layout = "  W E   T Y U   O P"
        black_line = "".join(
            self._fmt_key(ch) if ch != " " else " " for ch in black_layout
        )
        lines.append(black_line)

        # White keys row
        white_layout = "A S D F G H J K L"
        white_line = "".join(
            self._fmt_key(ch) if ch != " " else " " for ch in white_layout
        )
        lines.append(white_line)

        if not compact:
            lines.append("C Duty   M Mute   N Solo   Ctrl+D Instrument   Ctrl+O Mixer")

        return Text.from_markup("\n".join(lines))

    def press_key(self, key: str):
        """Mark a key as pressed."""
        self.pressed_keys.add(key.upper())
        self.refresh()

    def release_key(self, key: str):
        """Mark a key as released."""
        self.pressed_keys.discard(key.upper())
        self.refresh()

    def clear_all(self):
        """Clear all pressed keys."""
        self.pressed_keys.clear()
        self.refresh()
