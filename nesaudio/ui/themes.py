"""
Switchable retro console visual themes for NESAUDIO.
"""

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class RetroTheme:
    key: str
    label: str
    css_class: str
    wave_style: str
    axis_style: str
    spectrum_styles: Tuple[str, str, str, str, str, str]  # idle -> peak
    channel_styles: Dict[str, str]


THEMES: Dict[str, RetroTheme] = {
    "nes": RetroTheme(
        key="nes",
        label="Classic NES",
        css_class="theme-nes",
        wave_style="bright_cyan bold",
        axis_style="grey35",
        spectrum_styles=("grey37", "dark_green", "green", "yellow", "red", "bright_red bold"),
        channel_styles={
            "pulse1": "bright_cyan",
            "pulse2": "bright_green",
            "triangle": "yellow",
            "noise": "magenta",
            "dmc": "bright_red",
        },
    ),
    "famicom": RetroTheme(
        key="famicom",
        label="Famicom Gold",
        css_class="theme-famicom",
        wave_style="bold #f0c040",
        axis_style="#6b2d38",
        spectrum_styles=("#5a2a33", "#a83242", "#d9534f", "#f0a030", "#f8d050", "bold #fff3d6"),
        channel_styles={
            "pulse1": "bold #f0c040",
            "pulse2": "#fff3d6",
            "triangle": "#ff8866",
            "noise": "#e84855",
            "dmc": "#ffb84d",
        },
    ),
    "dmg": RetroTheme(
        key="dmg",
        label="Game Boy DMG",
        css_class="theme-dmg",
        wave_style="bold #9bbc0f",
        axis_style="#306230",
        spectrum_styles=("#1a421a", "#2b592b", "#306230", "#688e1b", "#8bac0f", "bold #9bbc0f"),
        channel_styles={
            "pulse1": "bold #9bbc0f",
            "pulse2": "#8bac0f",
            "triangle": "#6f9a1b",
            "noise": "#4f7d28",
            "dmc": "#9bbc0f",
        },
    ),
}

THEME_ORDER: Tuple[str, ...] = ("nes", "famicom", "dmg")
