"""Live mixer and instrument editing panels."""

from dataclasses import replace

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label

from ...audio.engine import AudioEngine
from ...audio.mixer import PROFILES
from ...config import NES_PULSE_DUTY_CYCLES
from ...music.instruments import PRESETS, Instrument
from ...music.parser import ChannelData, Note, Song
from ..widgets.oscilloscope import OscilloscopeWidget

_PANEL_CSS = """
.sound-panel {
    width: 66;
    max-width: 98%;
    height: auto;
    max-height: 100%;
    border: thick $accent;
    background: $surface;
    padding: 0 2;
}
.sound-panel Label { width: 100%; }
.sound-panel .panel-title { color: $accent; text-style: bold; }
.sound-panel .panel-help { color: $text-muted; }
"""


def _control(label: str, value: str, fill: float, active: bool) -> Text:
    count = round(22 * max(0.0, min(1.0, fill)))
    return Text(
        f" {'>' if active else ' '} {label:<16} {'━' * count}{'·' * (22 - count)}  {value:>10} ",
        style="bold reverse cyan" if active else "white",
    )


class MixerScreen(ModalScreen[None]):
    CSS = "MixerScreen { align: center middle; }" + _PANEL_CSS
    BINDINGS = [
        ("up", "move(-1)", "Up"), ("down", "move(1)", "Down"),
        ("left", "adjust(-1)", "Decrease"), ("right", "adjust(1)", "Increase"),
        ("tab", "profile", "Profile"), ("escape,enter", "close", "Back"),
    ]

    def __init__(self, engine: AudioEngine):
        super().__init__()
        self.engine = engine
        self.index = 0

    def compose(self) -> ComposeResult:
        with Vertical(classes="sound-panel"):
            yield Label("", classes="panel-title")
            yield Label("", id="mix-controls")
            yield Label("", id="mix-detail")
            yield Label("Tab Profile   Up/Down Select   Left/Right Adjust   Esc Back",
                        classes="panel-help")

    def on_mount(self) -> None:
        self._draw()

    def _draw(self) -> None:
        profile = self.engine.get_profile()
        self.query_one(".panel-title", Label).update(f"MIXER   /   {profile.upper()}")
        rows = Text()
        for i, (name, value) in enumerate(self.engine.studio_controls().items()):
            pan = i < 5
            eq = name in ("bass", "treble")
            label = f"{name} pan" if pan else name
            display = f"{value:+.0f} dB" if eq else f"{value:+.0%}" if pan else f"{value:.0%}"
            fill = (value + 1) / 2 if pan else (value + 12) / 24 if eq else value
            rows.append(_control(label, display, fill, self.index == i))
            rows.append("\n")
        self.query_one("#mix-controls", Label).update(rows)
        self.query_one("#mix-detail", Label).update({
            "classic": "Classic mono / soft note edges. Tab to change profiles.",
            "authentic": "NES mono / hard gates, fixed triangle, no soft limiter.",
            "studio": "Stereo / EQ, delay and room. Pan: left (-) to right (+).",
        }[profile])

    def action_move(self, direction: int) -> None:
        self.index = (self.index + direction) % len(self.engine.studio_controls())
        self._draw()

    def action_profile(self) -> None:
        index = PROFILES.index(self.engine.get_profile())
        self.engine.set_profile(PROFILES[(index + 1) % len(PROFILES)])
        self._draw()

    def action_adjust(self, direction: int) -> None:
        name, value = list(self.engine.studio_controls().items())[self.index]
        step = 1 if name in ("bass", "treble") else 0.05
        self.engine.set_studio_control(name, round(value + direction * step, 2))
        self._draw()

    def action_close(self) -> None:
        self.dismiss(None)


class InstrumentScreen(ModalScreen[Instrument | None]):
    CSS = """
    InstrumentScreen { align: center middle; }
    InstrumentScreen OscilloscopeWidget { height: 5; }
    """ + _PANEL_CSS
    BINDINGS = [
        ("up", "move(-1)", "Up"), ("down", "move(1)", "Down"),
        ("left", "adjust(-1)", "Decrease"), ("right", "adjust(1)", "Increase"),
        ("tab", "preset", "Preset"), ("space", "audition", "Audition"),
        ("enter", "apply", "Use"), ("escape", "cancel", "Cancel"),
    ]
    _FIELDS = (("decay", 0.05, 2.0), ("vibrato_depth", 0.05, 2.0),
               ("vibrato_rate", 0.5, 16.0), ("vibrato_delay", 0.025, 1.0))

    def __init__(self, engine: AudioEngine, patch: Instrument | None = None):
        super().__init__()
        self.engine = engine
        self.patch = replace(patch, duty=patch.duty[:8] or (0.5,),
                             envelope=patch.envelope[:8] or (15,)) if patch else PRESETS["lead"]
        self.patch_name = "custom" if patch else "lead"
        self.index = 0
        self.scope = OscilloscopeWidget()

    def compose(self) -> ComposeResult:
        with Vertical(classes="sound-panel"):
            yield Label("", classes="panel-title")
            yield self.scope
            yield Label("", id="patch-controls")
            yield Label("Tab Preset   Arrows Edit   Space Hear   Enter Use   Esc Back",
                        classes="panel-help")

    def on_mount(self) -> None:
        self._draw()

    def _draw(self) -> None:
        self.query_one(".panel-title", Label).update(f"INSTRUMENT   /   {self.patch_name.upper()}")
        rows = Text()
        for i, (field, values) in enumerate((("Duty", self.patch.duty), ("Level", self.patch.envelope))):
            rows.append(f"{field:7s} ")
            for j, value in enumerate(values):
                style = "reverse bold cyan" if self.index == j + i * 8 else "white"
                rows.append(f"{value:5.1%} " if i == 0 else f"  {int(value):2}  ", style)
            rows.append("\n")
        rows.append("Shape   " + "".join("▁▂▃▄▅▆▇█"[v // 2] * 6 for v in self.patch.envelope)
                    + "\n", style="green")
        for i, (field, _, maximum) in enumerate(self._FIELDS):
            val = getattr(self.patch, field)
            unit = "Hz" if field == "vibrato_rate" else "st" if field == "vibrato_depth" else "s"
            rows.append(_control(field, f"{val:g} {unit}", val / maximum, self.index == i + 16))
            rows.append("\n")
        self.query_one("#patch-controls", Label).update(rows)
        samples = self.engine.instrument_preview(self.patch, self.index % 8 if self.index < 16 else 0)
        self.scope.update_waveform(samples)

    def _steps(self) -> list[int]:
        return [*range(len(self.patch.duty)), *range(8, 8 + len(self.patch.envelope)), *range(16, 20)]

    def action_move(self, delta: int) -> None:
        steps = self._steps()
        i = steps.index(self.index) if self.index in steps else 0
        self.index = steps[(i + delta) % len(steps)]
        self._draw()

    def action_adjust(self, delta: int) -> None:
        if self.index < 8:
            duty = list(self.patch.duty)
            cycle = NES_PULSE_DUTY_CYCLES
            duty[self.index] = cycle[(cycle.index(duty[self.index]) + delta) % len(cycle)]
            self.patch = replace(self.patch, duty=tuple(duty))
        elif self.index < 16:
            env = list(self.patch.envelope)
            i = self.index - 8
            env[i] = max(0, min(15, env[i] + delta))
            self.patch = replace(self.patch, envelope=tuple(env))
        else:
            field, step, maximum = self._FIELDS[self.index - 16]
            value = round(getattr(self.patch, field) + delta * step, 3)
            self.patch = replace(self.patch, **{field: max(0.0, min(maximum, value))})
        self._draw()

    def action_preset(self) -> None:
        names = list(PRESETS)
        i = names.index(self.patch_name) if self.patch_name in names else -1
        self.patch_name = names[(i + 1) % len(names)]
        self.patch = PRESETS[self.patch_name]
        self.index = 0
        self._draw()

    def action_audition(self) -> None:
        song = Song(instruments={"test": self.patch}, channels={
            "pulse1": ChannelData(notes=[Note(0, "A4", 0.85, instrument="test")])
        })
        self.engine.load_song(song)
        self.engine.play_song()

    def action_apply(self) -> None:
        self.dismiss(self.patch)

    def action_cancel(self) -> None:
        self.dismiss(None)
