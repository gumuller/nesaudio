"""
Channel control widget
"""

from rich.text import Text
from textual.message import Message
from textual.widget import Widget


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
        lines = []

        status = "[green]●[/green]" if self.is_active else "[dim]○[/dim]"
        badges = ""
        if self.is_solo:
            badges += " [yellow bold]\\[SOLO][/yellow bold]"
        if not self.is_enabled:
            badges += " [red bold]\\[MUTE][/red bold]"
        lines.append(f"{status} [bold]{self.channel_name.upper()}[/bold]{badges}")

        key = self.channel_key
        if key in ("pulse1", "pulse2"):
            freq_str = f"{self.frequency:.1f}Hz" if (self.frequency > 0 and self.is_active) else "---"
            duty_pct = f"{self.duty_cycle * 100:g}%"
            lines.append(f"{freq_str:8s} Duty:{duty_pct}")
        elif key == "triangle":
            freq_str = f"{self.frequency:.1f} Hz" if (self.frequency > 0 and self.is_active) else "---"
            lines.append(f"Freq: {freq_str}")
        elif key == "noise":
            mode_short = "PER" if self.mode == "periodic" else "RND"
            lines.append(f"Per:{self.period:2d}  Mode:{mode_short}")
        elif key == "dmc":
            sample_str = "READY" if self.has_sample else "EMPTY"
            lines.append(f"Sample: {sample_str}")

        vol_pct = int(round(self.volume * 100))
        lines.append(f"VU:{self._vu_bar(self.level_meter)} V:{vol_pct:3d}%")

        return Text.from_markup("\n".join(lines))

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
