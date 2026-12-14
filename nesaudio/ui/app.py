"""
Main Textual application for NESAUDIO
"""

from pathlib import Path
import time
from typing import Dict, List, Optional, Tuple

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.timer import Timer
from textual.widgets import Label

from ..audio.engine import AudioEngine
from ..audio.mixer import PROFILES
from ..config import (
    COLOR_ACCENT,
    COLOR_NOISE,
    COLOR_PULSE1,
    COLOR_PULSE2,
    COLOR_TRIANGLE,
    NES_PULSE_DUTY_CYCLES,
    SPECTRUM_BINS,
    UI_UPDATE_FPS,
)
from ..music.library import list_songs
from ..music.instruments import Instrument
from ..music.pitch import hz_to_pitch, pitch_to_hz
from ..music.player import MusicPlayer
from ..presets.effects import PresetManager
from .preferences import Preferences
from .screens.help_screen import HelpScreen
from .screens.note_editor import NoteEditor
from .screens.sequencer_screen import StepSequencerScreen
from .screens.song_browser import SongBrowserScreen
from .screens.studio import InstrumentScreen, MixerScreen
from .themes import THEME_ORDER, THEMES
from .widgets.channel_control import ChannelControlWidget, ChannelSelected
from .widgets.keyboard import KeyboardWidget
from .widgets.oscilloscope import OscilloscopeWidget
from .widgets.piano_roll import PianoRollWidget
from .widgets.sfx_pad import SFXPadWidget, TransportAction
from .widgets.spectrum import SpectrumWidget
from .widgets.transport import ModeLine, Transport

# Keyboard to note mapping (C major + sharps)
KEY_TO_NOTE = {
    # White keys (C major scale)
    'a': 'C', 's': 'D', 'd': 'E', 'f': 'F',
    'g': 'G', 'h': 'A', 'j': 'B', 'k': 'C', 'l': 'D',
    # Black keys (sharps)
    'w': 'C#', 'e': 'D#', 't': 'F#', 'y': 'G#', 'u': 'A#',
    'o': 'C#', 'p': 'D#',
}

# Reverse lookup from pitch class (e.g. 'C', 'C#') to primary keyboard key for auto-lit playback.
_NOTE_CLASS_TO_KEY = {
    'C': 'a', 'C#': 'w', 'D': 's', 'D#': 'e', 'E': 'd', 'F': 'f',
    'F#': 't', 'G': 'g', 'G#': 'y', 'A': 'h', 'A#': 'u', 'B': 'j',
}

# Left-to-right keyboard mapping onto all 16 NES noise periods (0 = highest, 15 = lowest)
KEY_TO_NOISE_PERIOD = {
    'a': 0, 'w': 1, 's': 2, 'e': 3, 'd': 4, 'f': 5, 't': 6, 'g': 7,
    'y': 8, 'h': 9, 'u': 10, 'j': 11, 'k': 12, 'o': 13, 'l': 14, 'p': 15,
}

_CHANNEL_LABELS = (
    ("pulse1", "Pulse 1"),
    ("pulse2", "Pulse 2"),
    ("triangle", "Triangle"),
    ("noise", "Noise"),
    ("dmc", "DMC"),
)

_POLY_VOICES = ("pulse1", "pulse2", "triangle")
_POLY_MODES = ("mono", "poly", "arp")
_VIZ_MODES = ("spectrum", "oscilloscope", "piano_roll", "split")


class NESAudioApp(App):
    """Main NESAUDIO interactive Textual application."""

    CSS = f"""
    Screen {{
        background: $surface;
    }}

    /* --- Retro Console Themes --- */
    Screen.theme-nes {{
        background: #0f0f12;
        color: #f0f0f0;
    }}

    Screen.theme-famicom {{
        background: #24090f;
        color: #fff3d6;
    }}
    Screen.theme-famicom #left-panel {{
        border: solid #f0c040;
    }}
    Screen.theme-famicom #viz-container {{
        border: solid #e84855;
    }}
    Screen.theme-famicom #transport-container {{
        border: solid #f0c040;
    }}
    Screen.theme-famicom #keyboard-container {{
        border: solid #d9534f;
    }}
    Screen.theme-famicom .channel-widget {{
        border: solid #7a2634;
    }}
    Screen.theme-famicom .channel-widget.selected {{
        border: heavy #f0c040;
    }}

    Screen.theme-dmg {{
        background: #0f380f;
        color: #9bbc0f;
    }}
    Screen.theme-dmg #left-panel,
    Screen.theme-dmg #viz-container,
    Screen.theme-dmg #transport-container,
    Screen.theme-dmg #keyboard-container {{
        border: solid #8bac0f;
    }}
    Screen.theme-dmg .channel-widget {{
        border: solid #306230;
    }}
    Screen.theme-dmg .channel-widget.selected {{
        border: heavy #9bbc0f;
    }}

    #main-container {{
        width: 100%;
        height: 1fr;
    }}

    #mode-line, #key-line {{
        width: 100%; height: 1; padding: 0 1;
        background: $panel; color: $text;
    }}

    #key-line {{
        color: $text-muted;
    }}

    #left-panel {{
        width: 29;
        height: 100%;
        border: solid {COLOR_PULSE1};
        padding: 0 1;
    }}

    #right-panel {{
        width: 1fr;
        height: 100%;
        padding: 0 1;
    }}

    #viz-container {{
        height: 1fr;
        min-height: 6;
        border: solid {COLOR_PULSE2};
        padding: 0 1;
        margin: 1 0;
    }}

    #viz-header {{ height: 1; width: 100%; }}

    #viz-body {{
        height: 1fr;
        width: 100%;
    }}

    #viz-body SpectrumWidget,
    #viz-body OscilloscopeWidget,
    #viz-body PianoRollWidget {{
        width: 1fr;
        height: 1fr;
    }}

    #transport-container {{
        height: 6;
        border: solid {COLOR_NOISE};
        padding: 0 1;
    }}

    Transport {{ width: 100%; height: 1fr; }}

    #sfx-pad-container {{
        height: 2;
        margin-bottom: 1;
    }}

    #keyboard-container {{
        height: 6;
        border: solid {COLOR_TRIANGLE};
        padding: 0 1;
    }}

    #info-container {{
        height: 1;
        padding: 0 1;
        color: {COLOR_ACCENT};
    }}

    #info-container Label {{ height: 1; width: 100%; }}

    .channel-widget {{
        height: 1fr;
        border: solid #3b6ea5;
        padding: 0 1;
    }}

    Screen.compact #left-panel {{ width: 22; padding: 0; }}
    Screen.compact .channel-widget {{ border: none; border-left: solid #3b6ea5; padding: 0 1; }}
    Screen.compact .channel-widget.selected {{ border-left: heavy {COLOR_ACCENT}; }}
    Screen.compact #keyboard-container {{ height: 5; }}
    Screen.compact #transport-container {{ height: 5; }}
    Screen.compact #viz-container {{ margin: 0; }}
    Screen.compact #sfx-pad-container {{ margin-bottom: 0; }}
    Screen.focus-viz #left-panel, Screen.focus-viz #keyboard-container,
    Screen.focus-viz #sfx-pad-container, Screen.focus-viz #info-container {{ display: none; }}

    .channel-widget.selected {{
        border: heavy {COLOR_ACCENT};
    }}
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("escape", "exit_view", "Exit view"),
        ("1", "select_channel('pulse1')", "P1"),
        ("2", "select_channel('pulse2')", "P2"),
        ("3", "select_channel('triangle')", "Tri"),
        ("4", "select_channel('noise')", "Noi"),
        ("5", "select_channel('dmc')", "DMC"),
        ("z", "octave_down", "Oct-"),
        ("x", "octave_up", "Oct+"),
        ("v", "cycle_poly_mode", "Poly/Arp"),
        ("c", "cycle_channel_param", "Duty/Mode"),
        ("m", "toggle_mute", "Mute"),
        ("n", "toggle_solo", "Solo"),
        ("minus", "channel_volume_down", "ChVol-"),
        ("equals_sign", "channel_volume_up", "ChVol+"),
        ("left_square_bracket", "master_volume_down", "MVol-"),
        ("right_square_bracket", "master_volume_up", "MVol+"),
        ("b", "open_song_browser", "Songs"),
        ("comma", "prev_song", "Prev"),
        ("full_stop", "next_song", "Next"),
        ("space", "toggle_playback", "Play/Pause"),
        ("0", "stop_playback", "Stop"),
        ("left", "seek_backward", "Seek-"),
        ("right", "seek_forward", "Seek+"),
        Binding("tab", "toggle_loop", "Loop", priority=True),
        ("i", "open_sequencer", "Seq"),
        ("enter", "takeover", "Perform"),
        ("ctrl+a", "mark_a", "Set A"),
        ("ctrl+b", "mark_b", "Set B"),
        ("ctrl+l", "clear_markers", "Clear A-B"),
        ("ctrl+o", "mixer", "Mixer"),
        ("ctrl+d", "instrument", "Instrument"),
        ("ctrl+e", "edit_current", "Edit note"),
        ("ctrl+f", "fullscreen", "Focus"),
        ("ctrl+r", "crt", "CRT"),
        ("ctrl+up", "native_track(1)", "Next subtrack"),
        ("ctrl+down", "native_track(-1)", "Previous subtrack"),
        ("r", "toggle_recording", "Rec"),
        ("f1", "trigger_effect('jump')", "Jump"),
        ("f2", "trigger_effect('coin')", "Coin"),
        ("f3", "trigger_effect('powerup')", "Powerup"),
        ("f4", "trigger_effect('shoot')", "Shoot"),
        ("f5", "trigger_effect('hit')", "Hit"),
        ("f6", "trigger_effect('explosion')", "Explosion"),
        ("f7", "cycle_theme", "Theme"),
        ("f8", "cycle_visualizer", "Viz"),
        ("f9", "speed_down", "Spd-"),
        ("f10", "speed_up", "Spd+"),
        ("f11", "toggle_region", "NTSC/PAL"),
        ("f12", "toggle_authentic_triangle", "TriHW"),
        ("question_mark", "open_help", "Help"),
    ]

    current_octave = reactive(4)
    current_channel = reactive("pulse1")
    is_recording = reactive(False)
    loop_song = reactive(False)
    poly_mode = reactive("mono")
    viz_mode = reactive("spectrum")
    theme_name = reactive("nes")

    # After key-repeat is active, gap before considering the key released.
    NOTE_OFF_TIMEOUT = 0.15
    # Initial press timeout — must exceed the OS key-repeat delay (~300-500ms).
    NOTE_OFF_INITIAL_TIMEOUT = 0.6

    def __init__(self, audio_engine: Optional[AudioEngine] = None,
                 start_audio: bool = True, settings_path: Path | None = None):
        super().__init__()
        self.audio_engine: Optional[AudioEngine] = audio_engine
        self._start_audio = start_audio
        self.music_player: Optional[MusicPlayer] = None
        self.preset_manager: Optional[PresetManager] = None
        # key -> (channel_name, last_timestamp, press_count, pitch_or_period)
        self.pressed_keys: Dict[str, Tuple[str, float, int, float]] = {}
        self._note_off_timer: Optional[Timer] = None
        self._playlist: List[Path] = []
        self._playlist_idx: int = -1
        self._queue_mode = False
        self._advance_on_end = False
        self._marker_a: float | None = None
        self._preview_timer: Timer | None = None
        self._audition_state: tuple[bool, bool, float, tuple[float, float] | None] | None = None
        self._patch: Instrument | None = None
        self.crt = False
        self.focus_viz = False
        if settings_path is None and start_audio:
            settings_path = Path.home() / ".nesaudio" / "settings.json"
        self.preferences = Preferences(settings_path)

        # Widgets
        self.viz_header: Optional[Label] = None
        self.spectrum_widget: Optional[SpectrumWidget] = None
        self.oscilloscope_widget: Optional[OscilloscopeWidget] = None
        self.piano_roll_widget: Optional[PianoRollWidget] = None
        self.keyboard_widget: Optional[KeyboardWidget] = None
        self.channel_widgets: Dict[str, ChannelControlWidget] = {}
        self.transport_label: Optional[Transport] = None
        self.info_label: Optional[Label] = None
        self.mode_line = ModeLine()
        self._viz_caption = ""

    def compose(self) -> ComposeResult:
        """Create UI layout."""
        yield self.mode_line

        with Container(id="main-container"):
            with Horizontal():
                # Left panel - Channel controls with VU meters
                with VerticalScroll(id="left-panel"):
                    yield Label(" VOICES  /  1-5", classes="section-title")
                    for key, title in _CHANNEL_LABELS:
                        classes = "channel-widget selected" if key == self.current_channel else "channel-widget"
                        widget = ChannelControlWidget(title, channel_key=key, classes=classes)
                        self.channel_widgets[key] = widget
                        yield widget

                # Right panel - Visualizer, transport, clickable pad, keyboard, info
                with Vertical(id="right-panel"):
                    with Container(id="transport-container"):
                        self.transport_label = Transport()
                        yield self.transport_label

                    with Container(id="viz-container"):
                        self.viz_header = Label("", id="viz-header", markup=False)
                        yield self.viz_header
                        with Horizontal(id="viz-body"):
                            self.spectrum_widget = SpectrumWidget(bins=SPECTRUM_BINS)
                            yield self.spectrum_widget
                            self.oscilloscope_widget = OscilloscopeWidget()
                            yield self.oscilloscope_widget
                            self.piano_roll_widget = PianoRollWidget()
                            yield self.piano_roll_widget

                    with Container(id="sfx-pad-container"):
                        yield SFXPadWidget()

                    with Container(id="keyboard-container"):
                        self.keyboard_widget = KeyboardWidget()
                        yield self.keyboard_widget

                    with Container(id="info-container"):
                        self.info_label = Label("🎹 NESAUDIO v1.0 - Live Mode", markup=False)
                        yield self.info_label

        yield Label("B Shelf   Enter Play part   I Tracker   F8 View   ^O Mix   R Rec   ? Help   Q",
                    id="key-line", markup=False)

    def on_mount(self) -> None:
        """Initialize audio engine, playlist, visualizer mode, and theme."""
        if self.audio_engine is None:
            self.audio_engine = AudioEngine()

        self.music_player = MusicPlayer(self.audio_engine)
        self.preset_manager = PresetManager(self.audio_engine)
        self._playlist = list_songs(include_native=True)
        self._read_preferences()
        self.screen.set_class(self.size.width < 108 or self.size.height < 35, "compact")

        audio_status = "Audio ready"
        if self._start_audio:
            try:
                self.audio_engine.start()
                audio_status = "Audio engine started"
            except Exception as e:
                audio_status = f"Audio unavailable ({e})"

        self.set_interval(1.0 / UI_UPDATE_FPS, self.update_display)
        self._apply_theme(self.theme_name)
        self._apply_visualizer_mode(self.viz_mode)
        self._refresh_selection_styles()
        self.update_info(f"{audio_status}  /  Octave {self.current_octave}  /  ? Help")
        self.update_display()

    def on_resize(self, event: events.Resize) -> None:
        if self.screen_stack:
            self.screen_stack[0].set_class(event.size.width < 108 or event.size.height < 35, "compact")

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if len(self.screen_stack) > 1 and action in ("toggle_loop", "seek_forward", "seek_backward"):
            return False
        return super().check_action(action, parameters)

    def _read_preferences(self) -> None:
        engine = self.audio_engine
        data = self.preferences.settings
        if not engine or not data:
            return
        if data.get("theme") in THEME_ORDER:
            self.theme_name = data["theme"]
        if data.get("viz") in _VIZ_MODES:
            self.viz_mode = data["viz"]
        self.crt = bool(data.get("crt", False))
        self.loop_song = bool(data.get("loop", False))
        if data.get("profile") in PROFILES:
            engine.set_profile(data["profile"])
        if data.get("region") in ("ntsc", "pal"):
            engine.set_region(data["region"])
        if data.get("poly") in _POLY_MODES:
            self.poly_mode = data["poly"]
        try:
            engine.set_master_volume(float(data.get("master", 0.7)))
            engine.set_playback_speed(float(data.get("speed", 1.0)))
            if isinstance(data.get("studio"), dict):
                for key, value in data["studio"].items():
                    engine.set_studio_control(key, float(value))
            if data.get("patch"):
                self._patch = Instrument.parse(data["patch"])
                engine.set_live_instrument(self._patch)
        except (TypeError, ValueError, OverflowError):
            self.update_info("Ignored invalid audio preferences")

    def _save_preferences(self) -> None:
        engine = self.audio_engine
        if not engine or not self.preferences.path:
            return
        self.preferences.settings = {
            "theme": self.theme_name, "viz": self.viz_mode, "crt": self.crt,
            "loop": self.loop_song, "poly": self.poly_mode, "profile": engine.get_profile(),
            "studio": engine.studio_controls(), "region": engine.get_region(),
            "master": engine.get_master_volume(), "speed": engine.get_playback_speed(),
            "patch": self._patch.to_dict() if self._patch else None,
        }
        try:
            self.preferences.save()
        except OSError as exc:
            self.update_info(f"Could not save preferences: {exc}")

    def _apply_theme(self, key: str) -> None:
        theme = THEMES.get(key, THEMES["nes"])
        for t in THEMES.values():
            self.screen.remove_class(t.css_class)
        self.screen.add_class(theme.css_class)

        if self.spectrum_widget:
            self.spectrum_widget.set_theme_styles(theme.spectrum_styles)
        if self.oscilloscope_widget:
            self.oscilloscope_widget.set_theme_styles(theme.wave_style, theme.axis_style)
        if self.piano_roll_widget:
            self.piano_roll_widget.set_theme_styles(theme.channel_styles)

    def _apply_visualizer_mode(self, mode: str) -> None:
        if self.spectrum_widget:
            self.spectrum_widget.display = mode in ("spectrum", "split")
            self.spectrum_widget.crt = self.crt
        if self.oscilloscope_widget:
            self.oscilloscope_widget.display = mode in ("oscilloscope", "split")
            self.oscilloscope_widget.crt = self.crt
        if self.piano_roll_widget:
            self.piano_roll_widget.display = mode == "piano_roll"
            self.piano_roll_widget.crt = self.crt

        labels = {
            "spectrum": "SPECTRUM ANALYZER",
            "oscilloscope": "BRAILLE OSCILLOSCOPE",
            "piano_roll": "LIVE PIANO ROLL",
            "split": "SPLIT (SPECTRUM + OSCILLOSCOPE)",
        }
        if self.viz_header:
            theme_lbl = THEMES.get(self.theme_name, THEMES["nes"]).label
            crt = " / CRT" if self.crt else ""
            self._viz_caption = f"{labels.get(mode, mode.upper())}  /  {theme_lbl}{crt}"
            self.viz_header.update(self._viz_caption)

    def _refresh_selection_styles(self) -> None:
        for name, widget in self.channel_widgets.items():
            if name == self.current_channel:
                widget.add_class("selected")
            else:
                widget.remove_class("selected")
        if self.keyboard_widget:
            if self.audio_engine:
                self.keyboard_widget.drum_names = self.audio_engine.dmc_samples()
            self.keyboard_widget.set_channel_mode(self.current_channel)
            self.keyboard_widget.set_poly_mode(self.poly_mode)

    def update_display(self):
        """Refresh visualizers, VU meters, auto-lit keyboard, and music transport."""
        if not self.audio_engine or len(self.screen_stack) > 1:
            return
        if self._advance_on_end and not self.audio_engine.is_song_playing():
            self._advance_on_end = False
            if self._playlist_idx + 1 < len(self._playlist):
                self.action_next_song()

        if self.spectrum_widget and self.spectrum_widget.display:
            spectrum_data = self.audio_engine.get_spectrum_data(SPECTRUM_BINS)
            self.spectrum_widget.update_spectrum(spectrum_data)

        if self.oscilloscope_widget and self.oscilloscope_widget.display:
            wave = self.audio_engine.get_waveform_data(256)
            self.oscilloscope_widget.update_waveform(wave)

        states = self.audio_engine.get_channel_states()
        traces = self.audio_engine.get_channel_waveforms()
        takeover = self.audio_engine.get_takeover()
        theme = THEMES[self.theme_name]
        for name, widget in self.channel_widgets.items():
            st = states.get(name)
            if st is not None:
                widget.update_trace(traces[name], theme.channel_styles[name], takeover == name)
                widget.update_state(
                    st["frequency"],
                    st["volume"],
                    st["duty_cycle"],
                    st["active"],
                    is_enabled=st["enabled"],
                    is_solo=st["solo"],
                    level_meter=st["level_meter"],
                    period=st["period"],
                    mode=st["mode"],
                    has_sample=st["has_sample"],
                )

        playing_song = bool(self.music_player and self.music_player.is_playing())
        song_time = self.music_player.get_current_time() if self.music_player else 0.0
        if self.viz_header:
            song = self.music_player.current_song if self.music_player else None
            pulse = (playing_song and song and self.music_player and not self.music_player.native
                     and not self.music_player.is_paused() and (song_time * song.tempo / 60) % 1 < 0.20)
            header = Text(self._viz_caption, "bold" if pulse else "dim", no_wrap=True)
            for key, glyph in (("noise", "N"), ("dmc", "D")):
                style = theme.channel_styles[key] if states[key]["level_meter"] > 0.06 else "dim"
                header.append(f"  ●{glyph}", style)
            self.viz_header.update(header)

        if self.piano_roll_widget and self.piano_roll_widget.display:
            show_score = bool(self.music_player and self.music_player.current_song
                              and not self.music_player.native and (playing_song or not self.pressed_keys))
            self.piano_roll_widget.update_state(song_time, show_score, states)

        # Auto-light keyboard keys to match notes currently playing during .nau playback!
        if self.keyboard_widget:
            if playing_song:
                lit: Dict[str, str] = {}
                for cname in ("triangle", "pulse2", "pulse1"):
                    st = states.get(cname)
                    if st and st["active"] and st["frequency"] > 0.0:
                        pitch_str = hz_to_pitch(st["frequency"])
                        note_cls = "".join(ch for ch in pitch_str if not ch.isdigit() and ch != "-")
                        k = _NOTE_CLASS_TO_KEY.get(note_cls)
                        if k:
                            lit[k] = theme.channel_styles.get(cname, "cyan")
                self.keyboard_widget.set_playback_keys(lit)
            else:
                self.keyboard_widget.set_playback_keys({})

        self._update_transport_bar()

    def _update_transport_bar(self) -> None:
        if not self.transport_label or not self.audio_engine or not self.music_player:
            return
        engine = self.audio_engine
        accent = THEMES[self.theme_name].channel_styles[self.current_channel]
        self.transport_label.update_player(
            self.music_player, len(self._playlist), self.loop_song, self._marker_a, accent
        )
        performing = bool(engine.get_takeover() or not self.music_player.is_playing())
        details = (f"{engine.get_profile().upper()}  {engine.get_region().upper()}  "
                   f"{engine.get_playback_speed():g}x  {engine.get_master_volume():.0%}")
        self.mode_line.update_modes(performing, accent, details, self.is_recording)

    def update_info(self, message: str):
        """Update info status line."""
        if self.info_label:
            rec_status = " [●REC]" if self.is_recording else ""
            self.info_label.update(f"{message}{rec_status}")

    def on_channel_selected(self, message: ChannelSelected) -> None:
        self.action_select_channel(message.channel_key)

    def on_mode_line_select(self, message: ModeLine.Select) -> None:
        if message.mode == "COMPOSE":
            self.action_open_sequencer()
        elif message.mode == "LISTEN":
            if self.audio_engine and self.audio_engine.get_takeover():
                self.action_takeover()
            else:
                self.action_open_song_browser()
        elif self.audio_engine and self.audio_engine.is_song_playing():
            if not self.audio_engine.get_takeover():
                self.action_takeover()
        else:
            self.update_info("Live keyboard ready   1-5: select voice")

    def on_transport_seek(self, message: Transport.Seek) -> None:
        if self.music_player:
            self.music_player.seek(message.seconds)

    def on_piano_roll_widget_point(self, message: PianoRollWidget.Point) -> None:
        if not self.music_player or not self.music_player.current_song:
            return
        if message.edit:
            self._begin_audition()
            self.push_screen(NoteEditor(self.music_player.current_song, self.current_channel,
                                        message.seconds, message.pitch), self._on_sequencer_saved)
        else:
            self.music_player.seek(message.seconds)

    def action_edit_current(self) -> None:
        if self.music_player and self.music_player.current_song and not self.music_player.native:
            self.on_piano_roll_widget_point(PianoRollWidget.Point(
                self.music_player.get_current_time(), f"C{self.current_octave}", True
            ))

    def on_transport_action(self, message: TransportAction) -> None:
        act = message.action
        if act.startswith("sfx:"):
            self.action_trigger_effect(act[4:])
        elif act == "prev":
            self.action_prev_song()
        elif act == "play":
            self.action_toggle_playback()
        elif act == "stop":
            self.action_stop_playback()
        elif act == "next":
            self.action_next_song()
        elif act == "viz":
            self.action_cycle_visualizer()
        elif act == "theme":
            self.action_cycle_theme()
        elif act == "seq":
            self.action_open_sequencer()
        elif act == "help":
            self.action_open_help()

    def on_key(self, event: events.Key) -> None:
        """Handle live keyboard note triggers."""
        if len(self.screen_stack) > 1:
            return
        key = event.key.lower()
        if key in KEY_TO_NOTE:
            self.play_note(key)

    def _allocate_poly_voice(self, key: str) -> str:
        """Allocate a free voice among pulse1/pulse2/triangle for 3-voice polyphony."""
        existing = self.pressed_keys.get(key)
        if existing and existing[0] in _POLY_VOICES:
            return existing[0]
        used = {entry[0] for entry in self.pressed_keys.values() if entry[0] in _POLY_VOICES}
        for voice in _POLY_VOICES:
            if voice not in used:
                return voice
        # Steal the oldest voice if 3 voices are already active.
        oldest = min(
            (item for item in self.pressed_keys.items() if item[1][0] in _POLY_VOICES),
            key=lambda item: item[1][1],
            default=None,
        )
        return oldest[1][0] if oldest else "pulse1"

    def play_note(self, key: str):
        """Play a note, chord voice, 60 Hz arpeggio, noise burst, or DMC sample."""
        if not self.audio_engine or key not in KEY_TO_NOTE:
            return

        ch_name = self.current_channel
        if self.audio_engine.is_song_playing():
            if self.audio_engine.is_song_paused():
                self.update_info("Resume playback before performing")
                return
            if self.audio_engine.get_takeover() != ch_name:
                self.update_info("Enter: take over a .nau voice first")
                return
        now = time.monotonic()
        prev = self.pressed_keys.get(key)
        prev_count = prev[2] if prev else 0

        if ch_name == "noise":
            period = KEY_TO_NOISE_PERIOD[key]
            self.audio_engine.noise_on(period)
            self.pressed_keys[key] = (ch_name, now, prev_count + 1, float(period))
            status_msg = f"Playing: Noise period {period} | Channel: NOISE"
        elif ch_name == "dmc":
            kit = self.audio_engine.dmc_samples()
            if not kit:
                return
            sample = kit[list(KEY_TO_NOTE).index(key) % len(kit)]
            self.audio_engine.dmc_on(sample)
            self.pressed_keys[key] = (ch_name, now, prev_count + 1, 0.0)
            status_msg = f"DMC / {sample}"
        else:
            note_name = KEY_TO_NOTE[key]
            octave = self.current_octave + (1 if key in ("k", "l", "o", "p") else 0)
            pitch = f"{note_name}{octave}"
            frequency = pitch_to_hz(pitch)

            if self.poly_mode == "poly" and not self.audio_engine.get_takeover():
                voice = self._allocate_poly_voice(key)
                self.audio_engine.note_on(voice, frequency)
                self.pressed_keys[key] = (voice, now, prev_count + 1, frequency)
                status_msg = f"Poly [{voice.upper()}]: {pitch} ({frequency:.1f} Hz) | Oct: {self.current_octave}"
            elif self.poly_mode == "arp":
                self.pressed_keys[key] = (ch_name, now, prev_count + 1, frequency)
                arp_freqs = sorted({
                    entry[3] for entry in self.pressed_keys.values() if entry[3] > 0.0
                })
                self.audio_engine.set_arp_notes(ch_name, arp_freqs)
                status_msg = (
                    f"Arp 60Hz ({len(arp_freqs)} notes) on {ch_name.upper()}: {pitch} | Oct: {self.current_octave}"
                )
            else:
                self.audio_engine.note_on(ch_name, frequency)
                self.pressed_keys[key] = (ch_name, now, prev_count + 1, frequency)
                status_msg = (
                    f"Playing: {pitch} ({frequency:.1f} Hz) on {ch_name.upper()} | Oct: {self.current_octave}"
                )

        if self._note_off_timer is None:
            self._note_off_timer = self.set_interval(
                self.NOTE_OFF_TIMEOUT / 2, self._check_note_off
            )

        if self.keyboard_widget:
            self.keyboard_widget.press_key(key)

        self.update_info(status_msg)

    def _release_all_live_keys(self) -> None:
        """Release all tracked live keys and send note_off to every touched channel."""
        if not self.pressed_keys:
            return
        if self.audio_engine and self.poly_mode == "arp" and self.current_channel in _POLY_VOICES:
            self.audio_engine.set_arp_notes(self.current_channel, [])
        channels_to_silence = {entry[0] for entry in self.pressed_keys.values()}
        self.pressed_keys.clear()
        if self.keyboard_widget:
            self.keyboard_widget.clear_all()
        if self.audio_engine:
            for ch_name in channels_to_silence:
                self.audio_engine.note_off(ch_name)
        if self._note_off_timer is not None:
            self._note_off_timer.stop()
            self._note_off_timer = None

    def _check_note_off(self):
        """Periodically detect released keys when OS key-repeat stops."""
        now = time.monotonic()
        released = []
        for key, (ch_name, last_time, count, _val) in self.pressed_keys.items():
            timeout = self.NOTE_OFF_TIMEOUT if count > 1 else self.NOTE_OFF_INITIAL_TIMEOUT
            if now - last_time > timeout:
                released.append((key, ch_name))

        if not released:
            return

        released_channels = set()
        for key, ch_name in released:
            del self.pressed_keys[key]
            released_channels.add(ch_name)
            if self.keyboard_widget:
                self.keyboard_widget.release_key(key)

        if self.audio_engine:
            if self.poly_mode == "arp" and self.current_channel in _POLY_VOICES:
                arp_freqs = sorted({
                    entry[3] for entry in self.pressed_keys.values() if entry[3] > 0.0
                })
                self.audio_engine.set_arp_notes(self.current_channel, arp_freqs)
            else:
                for ch_name in released_channels:
                    remaining = [
                        (k, entry)
                        for k, entry in self.pressed_keys.items()
                        if entry[0] == ch_name
                    ]
                    if not remaining:
                        self.audio_engine.note_off(ch_name)
                    else:
                        _, (_, _, _, val) = max(remaining, key=lambda item: item[1][1])
                        if ch_name == "noise":
                            self.audio_engine.noise_on(int(val))
                        elif ch_name != "dmc" and val > 0:
                            self.audio_engine.note_on(ch_name, val)

        if not self.pressed_keys and self._note_off_timer is not None:
            self._note_off_timer.stop()
            self._note_off_timer = None

    # --- Actions ------------------------------------------------------------

    def action_octave_down(self):
        if self.current_octave > 0:
            self.current_octave -= 1
            self.update_info(f"Octave: {self.current_octave}")

    def action_octave_up(self):
        if self.current_octave < 8:
            self.current_octave += 1
            self.update_info(f"Octave: {self.current_octave}")

    def action_select_channel(self, channel: str):
        if channel != self.current_channel:
            self._release_all_live_keys()
            if self.audio_engine and self.audio_engine.get_takeover():
                self.audio_engine.set_takeover(channel)
        self.current_channel = channel
        self._refresh_selection_styles()
        self.update_info(f"Channel: {channel.upper()} selected | Octave: {self.current_octave}")

    def action_cycle_poly_mode(self):
        self._release_all_live_keys()
        idx = (_POLY_MODES.index(self.poly_mode) + 1) % len(_POLY_MODES)
        self.poly_mode = _POLY_MODES[idx]
        self._refresh_selection_styles()
        labels = {"mono": "Mono", "poly": "3-Voice Polyphony", "arp": "60 Hz Chiptune Arpeggiator"}
        self.update_info(f"Play mode: {labels[self.poly_mode]}")

    def action_cycle_channel_param(self):
        if not self.audio_engine:
            return
        states = self.audio_engine.get_channel_states()
        ch = self.current_channel
        if ch in ("pulse1", "pulse2"):
            cur = states[ch]["duty_cycle"]
            idx = min(
                range(len(NES_PULSE_DUTY_CYCLES)),
                key=lambda i: abs(NES_PULSE_DUTY_CYCLES[i] - cur),
            )
            nxt = NES_PULSE_DUTY_CYCLES[(idx + 1) % len(NES_PULSE_DUTY_CYCLES)]
            self.audio_engine.set_channel_duty_cycle(ch, nxt)
            self.update_info(f"{ch.upper()} duty cycle: {nxt * 100:g}%")
        elif ch == "noise":
            nxt_mode = "periodic" if states["noise"]["mode"] == "random" else "random"
            self.audio_engine.set_noise_mode(nxt_mode)
            self.update_info(f"NOISE mode: {nxt_mode}")
        else:
            self.update_info(f"{ch.upper()} has no mode/duty toggle")

    def action_toggle_mute(self):
        if not self.audio_engine:
            return
        states = self.audio_engine.get_channel_states()
        ch = self.current_channel
        new_enabled = not states[ch]["enabled"]
        self.audio_engine.set_channel_enabled(ch, new_enabled)
        self.update_info(f"{ch.upper()}: {'UNMUTED' if new_enabled else 'MUTED'}")

    def action_toggle_solo(self):
        if not self.audio_engine:
            return
        soloed = self.audio_engine.toggle_solo(self.current_channel)
        if soloed:
            self.update_info(f"SOLO: {soloed.upper()}")
        else:
            self.update_info("Solo cleared — all channels restored")

    def _adjust_channel_volume(self, delta: float):
        if not self.audio_engine:
            return
        states = self.audio_engine.get_channel_states()
        ch = self.current_channel
        new_vol = max(0.0, min(1.0, round(states[ch]["volume"] + delta, 2)))
        self.audio_engine.set_channel_volume(ch, new_vol)
        self.update_info(f"{ch.upper()} volume: {int(round(new_vol * 100))}%")

    def action_channel_volume_down(self):
        self._adjust_channel_volume(-0.1)

    def action_channel_volume_up(self):
        self._adjust_channel_volume(0.1)

    def _adjust_master_volume(self, delta: float):
        if not self.audio_engine:
            return
        cur = self.audio_engine.get_master_volume()
        new_vol = max(0.0, min(1.0, round(cur + delta, 2)))
        self.audio_engine.set_master_volume(new_vol)
        self.update_info(f"Master volume: {int(round(new_vol * 100))}%")

    def action_master_volume_down(self):
        self._adjust_master_volume(-0.1)

    def action_master_volume_up(self):
        self._adjust_master_volume(0.1)

    def _begin_audition(self) -> None:
        if not self.music_player or not self.audio_engine or self._audition_state is not None:
            return
        self._release_all_live_keys()
        player = self.music_player
        self._audition_state = (player.is_playing(), player.is_paused(), player.get_current_time(),
                                self.audio_engine.get_practice_loop())
        self._advance_on_end = False
        player.stop()

    def _end_audition(self, restore: bool = True, *, resume: bool = True) -> None:
        if self._preview_timer:
            self._preview_timer.stop()
            self._preview_timer = None
        if not self.music_player or not self.audio_engine or self._audition_state is None:
            return
        playing, paused, seconds, practice = self._audition_state
        self._audition_state = None
        if restore:
            player = self.music_player
            player.restore()
            if practice:
                self.audio_engine.set_practice_loop(*practice)
            if playing and resume:
                player.play(loop=self.loop_song)
                self._advance_on_end = self._queue_mode
                if paused:
                    player.pause()
            if player.current_song and seconds < player.get_duration():
                player.seek(seconds)

    def _audition(self, path: Path | None) -> str:
        if not path or not self.audio_engine:
            return "No song selected"
        self._begin_audition()
        if self._preview_timer:
            self._preview_timer.stop()
        try:
            preview = MusicPlayer(self.audio_engine)
            preview.load(str(path))
            preview.play()
            self._preview_timer = self.set_timer(8.0, preview.stop)
            return f"Preview / {path.stem}   Enter Play   Esc Back"
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            self._end_audition()
            return str(exc)

    def action_open_song_browser(self):
        shelf = SongBrowserScreen(list_songs(include_native=True),
                                  preferences=self.preferences, preview=self._audition)

        def chosen(path: Path | None) -> None:
            self._save_preferences()
            if path:
                self._playlist = shelf.visible_songs.copy()
                self._queue_mode = shelf.category == "Playlist"
                self._on_song_chosen(path)
            else:
                self._end_audition()

        self.push_screen(shelf, chosen)

    def _on_song_chosen(self, path: Optional[Path], track: int = 1) -> None:
        if path is None or not self.music_player:
            return
        try:
            self._release_all_live_keys()
            self.music_player.load(str(path), track=track)
            self._end_audition(restore=False)
            self.music_player.play(loop=self.loop_song)
            self._marker_a = None
            self._advance_on_end = self._queue_mode
            self._refresh_selection_styles()
            if self.piano_roll_widget:
                self.piano_roll_widget.set_song(self.music_player.current_song)
            resolved = path.resolve()
            for idx, p in enumerate(self._playlist):
                if p.resolve() == resolved:
                    self._playlist_idx = idx
                    break
            info = self.music_player.get_song_info()
            self.update_info(f"Playing song: {info['title']} ({path.name})")
        except Exception as e:
            self._end_audition()
            self.update_info(f"Failed to load {path.name}: {e}")

    def action_native_track(self, delta: int) -> None:
        player = self.music_player
        if player and player.native and player.current_file:
            index = (player.native.track - 1 + delta) % player.native.count
            self._on_song_chosen(Path(player.current_file), index + 1)

    def action_prev_song(self):
        if not self._playlist:
            self._playlist = list_songs(include_native=True)
        if not self._playlist:
            self.update_info("No songs found in music/")
            return
        self._playlist_idx = (self._playlist_idx - 1) % len(self._playlist)
        self._on_song_chosen(self._playlist[self._playlist_idx])

    def action_next_song(self):
        if not self._playlist:
            self._playlist = list_songs(include_native=True)
        if not self._playlist:
            self.update_info("No songs found in music/")
            return
        self._playlist_idx = (self._playlist_idx + 1) % len(self._playlist)
        self._on_song_chosen(self._playlist[self._playlist_idx])

    def action_toggle_playback(self):
        if not self.music_player:
            return
        if not self.music_player.current_song:
            self.action_open_song_browser()
            return
        if self.music_player.is_playing():
            if self.music_player.is_paused():
                self.music_player.resume()
                self.update_info("Song resumed")
            else:
                self.music_player.pause()
                self.update_info("Song paused")
        else:
            self._release_all_live_keys()
            self.music_player.play(loop=self.loop_song)
            self._advance_on_end = self._queue_mode
            self.update_info(f"Playing song: {self.music_player.current_song.title}")

    def action_stop_playback(self):
        self._advance_on_end = False
        if self.music_player and self.music_player.is_playing():
            self._release_all_live_keys()
            self.music_player.stop()
            self.update_info("Playback stopped — Live Mode")

    def _seek_relative(self, delta_seconds: float):
        if len(self.screen_stack) > 1:
            return
        if not self.music_player or not self.music_player.current_song:
            return
        cur = self.music_player.get_current_time()
        dur = self.music_player.get_duration()
        target = max(0.0, min(dur, cur + delta_seconds))
        self.music_player.seek(target)
        self.update_info(f"Seek: {target:.1f}s / {dur:.1f}s")

    def action_seek_backward(self):
        self._seek_relative(-5.0)

    def action_seek_forward(self):
        self._seek_relative(5.0)

    def action_toggle_loop(self):
        if len(self.screen_stack) > 1:
            return
        self.loop_song = not self.loop_song
        if self.music_player:
            self.music_player.set_loop(self.loop_song)
        self.update_info(f"Loop: {'ON' if self.loop_song else 'OFF'}")

    def action_takeover(self) -> None:
        if not self.audio_engine or not self.music_player:
            return
        if not self.music_player.is_playing() or self.music_player.native:
            self.update_info("Play a .nau score to take over a channel")
            return
        self._release_all_live_keys()
        name = None if self.audio_engine.get_takeover() else self.current_channel
        self.audio_engine.set_takeover(name)
        if name:
            self.viz_mode = "piano_roll"
            self._apply_visualizer_mode(self.viz_mode)
        self.update_info(f"Your part: {name}   Enter: return to score" if name else "Score restored")

    def action_mark_a(self) -> None:
        if self.audio_engine and self.music_player and self.music_player.current_song:
            self.audio_engine.set_practice_loop()
            self._marker_a = self.music_player.get_current_time()
            self.update_info(f"A: {self._marker_a:.2f}s   Ctrl+B: set end")

    def action_mark_b(self) -> None:
        if not self.music_player or not self.audio_engine or self._marker_a is None:
            self.update_info("Set A with Ctrl+A first")
            return
        try:
            self.audio_engine.set_practice_loop(self._marker_a, self.music_player.get_current_time())
            self.update_info("Practice loop active   Ctrl+L: clear")
        except ValueError as exc:
            self.update_info(str(exc))

    def action_clear_markers(self) -> None:
        self._marker_a = None
        if self.audio_engine:
            self.audio_engine.set_practice_loop()
        self.update_info("Practice loop cleared")

    def action_speed_down(self):
        if not self.audio_engine:
            return
        nxt = self.audio_engine.set_playback_speed(round(self.audio_engine.get_playback_speed() - 0.25, 2))
        self.update_info(f"Playback speed: {nxt:.2f}x")

    def action_speed_up(self):
        if not self.audio_engine:
            return
        nxt = self.audio_engine.set_playback_speed(round(self.audio_engine.get_playback_speed() + 0.25, 2))
        self.update_info(f"Playback speed: {nxt:.2f}x")

    def action_toggle_region(self):
        if not self.audio_engine:
            return
        nxt = "pal" if self.audio_engine.get_region() == "ntsc" else "ntsc"
        self.audio_engine.set_region(nxt)
        self.update_info(f"APU Region: {nxt.upper()}")

    def action_toggle_authentic_triangle(self):
        if not self.audio_engine:
            return
        if self.audio_engine.get_profile() == "authentic":
            self.update_info("Authentic profile fixes the triangle at hardware volume")
            return
        nxt = not self.audio_engine.get_authentic_triangle()
        self.audio_engine.set_authentic_triangle(nxt)
        self.update_info(f"Authentic Hardware Triangle (fixed DAC 15): {'ON' if nxt else 'OFF'}")

    def action_cycle_theme(self):
        idx = (THEME_ORDER.index(self.theme_name) + 1) % len(THEME_ORDER)
        self.theme_name = THEME_ORDER[idx]
        self._apply_theme(self.theme_name)
        self._apply_visualizer_mode(self.viz_mode)
        self.update_info(f"Theme: {THEMES[self.theme_name].label}")

    def action_cycle_visualizer(self):
        idx = (_VIZ_MODES.index(self.viz_mode) + 1) % len(_VIZ_MODES)
        self.viz_mode = _VIZ_MODES[idx]
        self._apply_visualizer_mode(self.viz_mode)
        self.update_info(f"Visualizer: {self.viz_mode.replace('_', ' ').title()}")

    def action_fullscreen(self) -> None:
        self.focus_viz = not self.focus_viz
        self.screen.set_class(self.focus_viz, "focus-viz")

    def action_exit_view(self) -> None:
        if self.focus_viz:
            self.action_fullscreen()
        else:
            self.exit()

    def action_crt(self) -> None:
        self.crt = not self.crt
        self._apply_visualizer_mode(self.viz_mode)

    def action_mixer(self) -> None:
        if self.audio_engine:
            self.push_screen(MixerScreen(self.audio_engine))

    def action_instrument(self) -> None:
        if not self.audio_engine:
            return
        self._begin_audition()

        def chosen(patch: Instrument | None) -> None:
            self._end_audition()
            if patch and self.audio_engine:
                self._patch = patch
                self.audio_engine.set_live_instrument(patch)
                self.update_info("Custom instrument selected for live notes")

        self.push_screen(InstrumentScreen(self.audio_engine, self._patch), chosen)

    def action_open_sequencer(self):
        self._begin_audition()
        self.push_screen(
            StepSequencerScreen(audio_engine=self.audio_engine,
                                song=self.music_player.current_song if self.music_player else None),
            self._on_sequencer_saved,
        )

    def _on_sequencer_saved(self, saved_path: Optional[Path]) -> None:
        if saved_path is not None:
            self._queue_mode = False
            self._playlist = list_songs(include_native=True)
            self._on_song_chosen(saved_path)
        else:
            self._end_audition(resume=False)

    def action_open_help(self):
        self.push_screen(HelpScreen())

    def action_toggle_recording(self):
        if not self.audio_engine:
            return

        if self.is_recording:
            self.is_recording = False
            try:
                filepath = self.audio_engine.stop_recording()
                self.update_info(f"Recording saved: {filepath}" if filepath else "No audio recorded")
            except OSError as exc:
                self.update_info(f"Recording failed: {exc}")
        else:
            self.audio_engine.start_recording()
            self.is_recording = True
            self.update_info("Recording started...")

    def action_trigger_effect(self, effect_name: str):
        if self.audio_engine and self.audio_engine.is_song_playing():
            self.update_info("Sound effects are available in live play (0 to stop song)")
            return
        if self.preset_manager:
            if self.preset_manager.trigger(effect_name):
                self.update_info(f"Effect: {effect_name}")

    def on_unmount(self) -> None:
        self._release_all_live_keys()
        self._save_preferences()
        if self.audio_engine:
            self.audio_engine.stop()
