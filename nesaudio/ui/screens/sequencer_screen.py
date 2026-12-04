"""
Interactive 16-step x 4-track Pattern Sequencer screen with live preview & .nau export.
"""

from datetime import datetime
from pathlib import Path
from typing import List, Optional

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Label

from ...audio.engine import AudioEngine
from ...music.parser import ChannelData, NoiseNote, Note, Song
from ...music.pitch import SEMITONE_TO_NOTE, pitch_to_hz

_TRACK_NAMES = ("Pulse 1", "Pulse 2", "Triangle", "Noise")
_TRACK_DEFAULTS = (72, 64, 48, 6)  # C5, E4, C3, noise period 6
_STEPS = 16


def _midi_to_label(midi: int) -> str:
    octave = (midi // 12) - 1
    note = SEMITONE_TO_NOTE[midi % 12]
    return f"{note}{octave}"


class _PatternGridWidget(Widget):
    """Renders the 4x16 step matrix with cursor highlight."""

    def __init__(self, grid: List[List[Optional[int]]], **kwargs):
        super().__init__(**kwargs)
        self.grid = grid
        self.cursor_row = 0
        self.cursor_col = 0

    def render(self) -> Text:
        text = Text()
        # Step ruler
        text.append("TRACK     ", style="bold dim")
        for s in range(_STEPS):
            style = "bold yellow" if s % 4 == 0 else "dim"
            text.append(f"{s + 1:^4d}", style=style)
        text.append("\n")

        row_styles = ("bright_cyan", "bright_green", "yellow", "magenta")
        for r, name in enumerate(_TRACK_NAMES):
            text.append(f"{name:9s} ", style=f"bold {row_styles[r]}")
            for c in range(_STEPS):
                val = self.grid[r][c]
                if val is None:
                    cell = " ·  "
                    style = "dim"
                elif r == 3:
                    cell = f"P{val:02d} "
                    style = row_styles[r]
                else:
                    cell = f"{_midi_to_label(val):<4s}"
                    style = row_styles[r]

                if r == self.cursor_row and c == self.cursor_col:
                    text.append(cell, style="reverse bold white")
                else:
                    text.append(cell, style=style)
            text.append("\n")
        return text


class StepSequencerScreen(ModalScreen[Optional[Path]]):
    """Modal 16-step pattern composer that previews live and exports valid .nau files."""

    CSS = """
    StepSequencerScreen {
        align: center middle;
    }

    #seq-dialog {
        width: 82;
        max-width: 96%;
        height: 16;
        border: thick #f8b800;
        background: $surface;
        padding: 1 2;
    }

    #seq-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #seq-grid {
        height: 6;
    }

    #seq-status {
        margin-top: 1;
    }

    #seq-hint {
        color: $text-muted;
    }
    """

    BINDINGS = [
        ("up", "move(-1, 0)", "Up"),
        ("down", "move(1, 0)", "Down"),
        ("left", "move(0, -1)", "Left"),
        ("right", "move(0, 1)", "Right"),
        ("space", "toggle_step", "Toggle"),
        ("enter", "toggle_step", "Toggle"),
        ("right_square_bracket", "pitch_up", "Note+"),
        ("equals_sign", "pitch_up", "Note+"),
        ("left_square_bracket", "pitch_down", "Note-"),
        ("minus", "pitch_down", "Note-"),
        ("backspace", "clear_step", "Clear"),
        ("delete", "clear_step", "Clear"),
        ("c", "clear_all", "Clear All"),
        ("comma", "tempo_down", "BPM-"),
        ("full_stop", "tempo_up", "BPM+"),
        ("p", "toggle_preview", "Preview"),
        ("s", "export_nau", "Save .nau"),
        ("escape", "close", "Close"),
        ("q", "close", "Close"),
    ]

    def __init__(self, audio_engine: Optional[AudioEngine] = None,
                 output_dir: Optional[Path] = None):
        super().__init__()
        self.audio_engine = audio_engine
        self.output_dir = output_dir or Path("music")
        self.tempo = 140
        self.previewing = False
        self.grid: List[List[Optional[int]]] = self._starter_pattern()
        self.grid_widget: Optional[_PatternGridWidget] = None
        self.status_label: Optional[Label] = None

    @staticmethod
    def _starter_pattern() -> List[List[Optional[int]]]:
        # Pre-seed an energetic 16-step C-minor chiptune loop so users hear music immediately.
        p1: List[Optional[int]] = [
            72, None, 75, None, 79, None, 75, 77,
            79, None, 82, None, 84, None, 79, None,
        ]
        p2: List[Optional[int]] = [
            60, None, None, None, 63, None, None, None,
            67, None, None, None, 70, None, 67, None,
        ]
        tri: List[Optional[int]] = [
            48, None, 48, 55, 48, None, 51, None,
            46, None, 46, 53, 48, None, 55, None,
        ]
        noi: List[Optional[int]] = [
            12, None, 2, None, 6, None, 2, None,
            12, None, 2, 12, 6, None, 2, 2,
        ]
        return [p1, p2, tri, noi]

    def compose(self) -> ComposeResult:
        with Vertical(id="seq-dialog"):
            yield Label(
                f"🎛️ 16-STEP PATTERN SEQUENCER  |  Tempo: {self.tempo} BPM",
                id="seq-title",
                markup=False,
            )
            self.grid_widget = _PatternGridWidget(self.grid, id="seq-grid")
            yield self.grid_widget
            self.status_label = Label("Ready — press P to preview or S to save & play", id="seq-status", markup=False)
            yield self.status_label
            yield Label(
                "Arrows: Move  Space: Toggle  [/]: Pitch  ,/.: BPM  C: Clear  P: Preview  S: Save .nau  Esc: Close",
                id="seq-hint",
                markup=False,
            )

    def _update_header(self, status: Optional[str] = None) -> None:
        title = self.query_one("#seq-title", Label)
        play_tag = " [PREVIEWING]" if self.previewing else ""
        title.update(f"🎛️ 16-STEP PATTERN SEQUENCER  |  Tempo: {self.tempo} BPM{play_tag}")
        if status and self.status_label:
            self.status_label.update(status)
        if self.grid_widget:
            self.grid_widget.refresh()

    def build_song(self, title: str = "Sequencer Pattern") -> Song:
        """Compile the 4x16 grid into an executable Song object (4 beats = 16 sixteenth-notes)."""
        sec_per_step = (60.0 / self.tempo) * 0.25  # 16th note
        channels = {}

        for idx, (cname, duty, vol) in enumerate((
            ("pulse1", 0.25, 0.85),
            ("pulse2", 0.5, 0.55),
            ("triangle", 0.5, 0.78),
        )):
            notes: List[Note] = []
            for step, midi in enumerate(self.grid[idx]):
                if midi is not None:
                    pitch = _midi_to_label(midi)
                    notes.append(Note(
                        time=step * sec_per_step,
                        pitch=pitch,
                        duration=sec_per_step * 0.9,
                        volume=1.0,
                        frequency=pitch_to_hz(pitch),
                        decay=0.35 if cname != "triangle" else None,
                    ))
            channels[cname] = ChannelData(enabled=True, volume=vol, duty_cycle=duty, notes=notes)

        noise_notes: List[NoiseNote] = []
        for step, period in enumerate(self.grid[3]):
            if period is not None:
                noise_notes.append(NoiseNote(
                    time=step * sec_per_step,
                    period=int(period),
                    duration=sec_per_step * 0.8,
                    volume=0.85,
                    decay=0.09,
                ))
        channels["noise"] = ChannelData(
            enabled=True, volume=0.45, mode="random", noise_notes=noise_notes
        )

        return Song(
            title=title,
            composer="NESAUDIO Sequencer",
            tempo=self.tempo,
            time_signature="4/4",
            duration=_STEPS * sec_per_step,
            loop_start=0.0,
            channels=channels,
        )

    def export_to_file(self, dest: Optional[Path] = None) -> Path:
        """Write the 4x16 pattern to a human-readable .nau YAML file."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if dest is None:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = self.output_dir / f"pattern_{stamp}.nau"

        title = dest.stem.replace("_", " ").title()
        lines = [
            "# Created with NESAUDIO 16-Step Pattern Sequencer",
            f'title: "{title}"',
            'composer: "NESAUDIO Sequencer"',
            f"tempo: {self.tempo}",
            'time_signature: "4/4"',
            "loop_start_beat: 0.0",
            "",
            "channels:",
        ]

        for idx, (cname, duty, vol) in enumerate((
            ("pulse1", 0.25, 0.85),
            ("pulse2", 0.5, 0.55),
            ("triangle", None, 0.78),
        )):
            lines.append(f"  {cname}:")
            lines.append("    enabled: true")
            if duty is not None:
                lines.append(f"    duty_cycle: {duty}")
            lines.append(f"    volume: {vol}")
            lines.append("    notes:")
            for step, midi in enumerate(self.grid[idx]):
                if midi is not None:
                    b = step * 0.25
                    pitch = _midi_to_label(midi)
                    decay_part = ", decay: 0.35" if cname != "triangle" else ""
                    lines.append(f'      - {{beat: {b:g}, pitch: "{pitch}", beats: 0.23{decay_part}}}')
            lines.append("")

        lines.append("  noise:")
        lines.append("    enabled: true")
        lines.append('    mode: "random"')
        lines.append("    volume: 0.45")
        lines.append("    notes:")
        for step, period in enumerate(self.grid[3]):
            if period is not None:
                b = step * 0.25
                lines.append(f"      - {{beat: {b:g}, period: {period}, beats: 0.2, decay: 0.09}}")

        dest.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        return dest

    def _refresh_preview(self) -> None:
        if self.previewing and self.audio_engine:
            song = self.build_song()
            self.audio_engine.load_song(song)
            self.audio_engine.play_song(loop=True)

    def action_move(self, dr: int, dc: int) -> None:
        if not self.grid_widget:
            return
        self.grid_widget.cursor_row = (self.grid_widget.cursor_row + dr) % len(_TRACK_NAMES)
        self.grid_widget.cursor_col = (self.grid_widget.cursor_col + dc) % _STEPS
        self.grid_widget.refresh()

    def action_toggle_step(self) -> None:
        if not self.grid_widget:
            return
        r, c = self.grid_widget.cursor_row, self.grid_widget.cursor_col
        if self.grid[r][c] is None:
            self.grid[r][c] = _TRACK_DEFAULTS[r]
        else:
            self.grid[r][c] = None
        self._refresh_preview()
        self._update_header()

    def _adjust_pitch(self, delta: int) -> None:
        if not self.grid_widget:
            return
        r, c = self.grid_widget.cursor_row, self.grid_widget.cursor_col
        cur = self.grid[r][c]
        if cur is None:
            self.grid[r][c] = _TRACK_DEFAULTS[r]
        elif r == 3:
            # Noise: lower period = higher pitch
            self.grid[r][c] = max(0, min(15, cur - delta))
        else:
            self.grid[r][c] = max(36, min(96, cur + delta))
        self._refresh_preview()
        self._update_header()

    def action_pitch_up(self) -> None:
        self._adjust_pitch(1)

    def action_pitch_down(self) -> None:
        self._adjust_pitch(-1)

    def action_clear_step(self) -> None:
        if not self.grid_widget:
            return
        self.grid[self.grid_widget.cursor_row][self.grid_widget.cursor_col] = None
        self._refresh_preview()
        self._update_header()

    def action_clear_all(self) -> None:
        for r in range(len(_TRACK_NAMES)):
            for c in range(_STEPS):
                self.grid[r][c] = None
        self._refresh_preview()
        self._update_header("Pattern cleared")

    def action_tempo_down(self) -> None:
        self.tempo = max(60, self.tempo - 10)
        self._refresh_preview()
        self._update_header(f"Tempo: {self.tempo} BPM")

    def action_tempo_up(self) -> None:
        self.tempo = min(240, self.tempo + 10)
        self._refresh_preview()
        self._update_header(f"Tempo: {self.tempo} BPM")

    def action_toggle_preview(self) -> None:
        if not self.audio_engine:
            return
        if self.previewing:
            self.audio_engine.stop_song()
            self.previewing = False
            self._update_header("Preview stopped")
        else:
            self.previewing = True
            self._refresh_preview()
            self._update_header("Previewing loop...")

    def action_export_nau(self) -> None:
        if self.previewing and self.audio_engine:
            self.audio_engine.stop_song()
            self.previewing = False
        saved = self.export_to_file()
        self.dismiss(saved)

    def action_close(self) -> None:
        if self.previewing and self.audio_engine:
            self.audio_engine.stop_song()
            self.previewing = False
        self.dismiss(None)
