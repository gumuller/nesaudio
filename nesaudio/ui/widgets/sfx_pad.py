"""
Mouse-clickable retro transport, soundboard (SFX pads), and mode controls bar.
"""

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button


class TransportAction(Message):
    """Posted when a mouse-clickable transport or utility button is pressed."""

    def __init__(self, action: str) -> None:
        super().__init__()
        self.action = action


class SFXPadWidget(Widget):
    """Clickable transport controls, F1-F6 SFX soundboard, and mode quick buttons."""

    DEFAULT_CSS = """
    SFXPadWidget {
        height: 3;
        width: 100%;
    }

    SFXPadWidget Horizontal {
        height: 3;
        width: 100%;
        align: left middle;
    }

    SFXPadWidget Button {
        min-width: 5;
        height: 3;
        padding: 0 1;
        margin-right: 1;
    }
    """

    def compose(self) -> ComposeResult:
        with Horizontal():
            yield Button("⏮", id="btn-prev", variant="default")
            yield Button("▶/⏸", id="btn-play", variant="success")
            yield Button("■", id="btn-stop", variant="default")
            yield Button("⏭", id="btn-next", variant="default")
            yield Button("Viz", id="btn-viz", variant="primary")
            yield Button("Skin", id="btn-theme", variant="primary")
            yield Button("Seq", id="btn-seq", variant="primary")
            yield Button("Jump", id="sfx-jump", variant="warning")
            yield Button("Coin", id="sfx-coin", variant="warning")
            yield Button("Pwr", id="sfx-powerup", variant="warning")
            yield Button("Shot", id="sfx-shoot", variant="warning")
            yield Button("Hit", id="sfx-hit", variant="warning")
            yield Button("Boom", id="sfx-explosion", variant="error")
            yield Button("?", id="btn-help", variant="default")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("sfx-"):
            self.post_message(TransportAction(f"sfx:{btn_id[4:]}"))
        elif btn_id.startswith("btn-"):
            self.post_message(TransportAction(btn_id[4:]))
