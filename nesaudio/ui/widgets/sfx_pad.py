"""
Mouse-clickable retro transport, soundboard (SFX pads), and mode controls bar.
"""

from textual.app import ComposeResult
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
        layout: grid;
        grid-size: 7 2;
        grid-rows: 1 1;
        grid-gutter: 0 1;
        height: 2;
        width: 100%;
    }

    SFXPadWidget Button {
        width: 1fr; min-width: 1; height: 1;
        padding: 0; border: none !important;
    }
    """

    def compose(self) -> ComposeResult:
        yield Button("Prev", id="btn-prev")
        yield Button("Play", id="btn-play", variant="success")
        yield Button("Stop", id="btn-stop")
        yield Button("Next", id="btn-next")
        yield Button("Viz", id="btn-viz", variant="primary")
        yield Button("Skin", id="btn-theme", variant="primary")
        yield Button("Seq", id="btn-seq", variant="primary")
        for name, label in (("jump", "Jump"), ("coin", "Coin"), ("powerup", "Pwr"),
                            ("shoot", "Shot"), ("hit", "Hit"), ("explosion", "Boom")):
            yield Button(label, id=f"sfx-{name}", variant="warning")
        yield Button("?", id="btn-help")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("sfx-"):
            self.post_message(TransportAction(f"sfx:{btn_id[4:]}"))
        elif btn_id.startswith("btn-"):
            self.post_message(TransportAction(btn_id[4:]))
