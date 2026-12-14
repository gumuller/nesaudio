"""
Channel control widget
"""

import numpy as np
from rich.text import Text
from textual.message import Message
from textual.widget import Widget

from ...music.pitch import hz_to_pitch


class ChannelSelected(Message):
    """Posted when the user clicks a channel card."""

    def __init__(self, channel_key: str) -> None:
        super().__init__()
        self.channel_key = channel_key


class ChannelControlWidget(Widget):
    """Interactive status display for a single NES channel with live VU meter."""

    def __init__(self, channel_name: str, channel_key: str = "", **kwargs):
        super().__init__(**kwargs)
        self.channel_name = channel_name
        self.channel_key = channel_key or channel_name.lower().replace(" ", "")
        self.frequency = 0.0
        self.volume = 0.8
        self.duty_cycle = 0.5
        self.is_active = False
        self.is_enabled = True
        self.is_solo = False
        self.level_meter = 0.0
        self.period = 8
        self.mode = "random"
        self.has_sample = False
        self.scope = ""
        self.voice_style = "cyan"
        self.performer = False

    def update_trace(self, samples: np.ndarray, style: str, performer: bool) -> None:
        width = max(8, self.size.width - 1)
        peak = float(samples.max())
        if peak > 0:
            wave = samples / peak
            # Use the last rising crossing with room for a full trace.
            crossings = np.flatnonzero((wave[:127] <= 0.5) & (wave[1:128] > 0.5))
            start = int(crossings[-1]) if len(crossings) else 0
            levels = wave[start + np.linspace(0, 127, width, dtype=int)]
            trace = "".join("▁▂▃▄▅▆▇█"[v] for v in np.clip(np.rint(levels * 7), 0, 7).astype(int))
        else:
            trace = "─" * width
        if (trace, style, performer) != (self.scope, self.voice_style, self.performer):
            self.scope, self.voice_style, self.performer = trace, style, performer
            self.refresh()

    def on_click(self) -> None:
        self.post_message(ChannelSelected(self.channel_key))

    @staticmethod
    def _vu_bar(level: float, width: int = 8) -> str:
        lit = int(round(max(0.0, min(1.0, level)) * width))
        parts = []
        for i in range(width):
            if i < lit:
                if i >= width - 2:
                    parts.append("[red]▰[/red]")
                elif i >= width - 4:
                    parts.append("[yellow]▰[/yellow]")
                else:
                    parts.append("[green]▰[/green]")
            else:
                parts.append("[dim]▱[/dim]")
        return "".join(parts)

    def render(self) -> Text:
        """Render the channel control card."""
        compact = self.size.width < 20 or self.size.height < 4
        status = "●" if self.is_active else "○"
        note = hz_to_pitch(self.frequency) if self.frequency > 0 else "---"
        detail = f"{self.frequency:6.1f} Hz"
        if self.channel_key.startswith("pulse"):
            detail += f"   {self.duty_cycle:.1%}"
        elif self.channel_key == "noise":
            note, detail = f"P{self.period:02}", self.mode.upper()
        elif self.channel_key == "dmc":
            note, detail = "PCM" if self.has_sample else "---", "Sample bank"
        badge = "MUTE" if not self.is_enabled else "SOLO" if self.is_solo else "YOU" if self.performer else note
        text = Text(f"{status} {self.channel_name.upper():8} {badge}", f"bold {self.voice_style}")
        text.append("\n" + self.scope, self.voice_style if self.is_active else "dim")
        if not compact:
            text.append("\n" + detail, "dim")
        if self.size.height >= 3:
            text.append("\n")
            text.append_text(Text.from_markup(self._vu_bar(self.level_meter)))
            text.append(f"  {self.volume:4.0%}", "bold")
        return text

    def update_state(
        self,
        frequency: float,
        volume: float,
        duty_cycle: float,
        is_active: bool,
        *,
        is_enabled: bool = True,
        is_solo: bool = False,
        level_meter: float = 0.0,
        period: int = 8,
        mode: str = "random",
        has_sample: bool = False,
    ):
        """Update channel state and refresh only if something changed."""
        meter_q = round(level_meter, 2)
        changed = (
            self.frequency != frequency
            or self.volume != volume
            or self.duty_cycle != duty_cycle
            or self.is_active != is_active
            or self.is_enabled != is_enabled
            or self.is_solo != is_solo
            or self.level_meter != meter_q
            or self.period != period
            or self.mode != mode
            or self.has_sample != has_sample
        )
        if changed:
            self.frequency = frequency
            self.volume = volume
            self.duty_cycle = duty_cycle
            self.is_active = is_active
            self.is_enabled = is_enabled
            self.is_solo = is_solo
            self.level_meter = meter_q
            self.period = period
            self.mode = mode
            self.has_sample = has_sample
            self.refresh()
