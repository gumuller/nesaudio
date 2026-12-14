"""
Quick-reference Help modal screen for NESAUDIO.
"""

from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Label

_HELP_TEXT = """\
LISTEN / PERFORM / COMPOSE
  B                    Cartridge shelf: Space preview, Enter play
  F / V / C / B        Star / favorites / cycle genres / all (in shelf)
  N / A / L            New list / add or remove / browse playlists
  Ctrl+Up / Down       Next / previous NSF or NSFe subtrack
  Enter                Take over selected .nau voice / give it back
  Ctrl+A / B / L       Set practice start / end / clear range
  Ctrl+O               Mixer: Tab profile, arrows pan/EQ/delay/reverb
  Ctrl+D               Instrument: Tab preset, arrows edit, Space hear
  Ctrl+F / Ctrl+R      Fullscreen visualization / CRT scanlines
  Click timeline/roll  Seek; Shift+click roll to edit selected voice
  Ctrl+E               Edit the current step of the selected .nau voice

LIVE PLAY & PERFORMANCE
  A S D F G H J K L    White piano keys (or Noise periods when Noise selected)
  W E   T Y U   O P    Black piano keys (sharps)
  Z / X                Octave down / up
  V                    Cycle Play Mode: MONO → POLY-3 → 60 Hz ARP
  1 – 5 (or click)     Select Pulse 1 / Pulse 2 / Triangle / Noise / DMC

MIXER & HARDWARE
  C                    Cycle Pulse duty (12.5–75%) or Noise mode (RND/PER)
  M / N                Mute / Solo selected channel
  - / =                Selected channel volume down / up
  [ / ]                Master volume down / up
  F11                  Toggle APU clock region: NTSC (1.79 MHz) / PAL (1.66 MHz)
  F12                  Toggle Authentic Triangle fixed hardware volume

MUSIC PLAYER & SEQUENCER
  B                    Open .nau Song Browser
  , / .                Previous / Next song in playlist
  Space / 0            Play-Pause / Stop playback
  ← / →                Seek −5s / +5s
  Tab                  Toggle song loop
  F9 / F10             Playback speed −0.25x / +0.25x (0.5x – 2.0x)
  I                    Compose: 5-track pattern order, effects and .nau
  Ctrl+N / D / R / X   New / copy / link / remove bar (in tracker)
  Tab / E / D / H      Patch / effect / design / hold (in tracker)

VISUALS, SFX & RECORDING
  F7                   Cycle Theme: Classic NES / Famicom Gold / Game Boy DMG
  F8                   Cycle Visualizer: Spectrum / Oscilloscope / Piano Roll / Split
  F1 – F6              Jump, Coin, Power-up, Shoot, Hit, Explosion
  R                    Start / Stop WAV recording (recordings/)
  ?                    Toggle this Help overlay
  Q / Esc              Quit NESAUDIO
"""


class HelpScreen(ModalScreen[None]):
    """Keyboard & feature reference overlay."""

    CSS = """
    HelpScreen {
        align: center middle;
    }

    #help-dialog {
        width: 82;
        max-width: 94%;
        height: 28;
        max-height: 90%;
        border: thick cyan;
        background: $surface;
        padding: 1 2;
    }

    #help-title {
        text-style: bold;
        margin-bottom: 1;
    }

    #help-footer {
        color: $text-muted;
        margin-top: 1;
    }
    """

    BINDINGS = [
        ("escape", "close", "Close"),
        ("q", "close", "Close"),
        ("question_mark", "close", "Close"),
    ]

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help-dialog"):
            yield Label("🎮 NESAUDIO — QUICK REFERENCE", id="help-title", markup=False)
            yield Label(_HELP_TEXT, id="help-body", markup=False)
            yield Label("Press Esc, Q, or ? to close", id="help-footer", markup=False)

    def action_close(self) -> None:
        self.dismiss(None)
