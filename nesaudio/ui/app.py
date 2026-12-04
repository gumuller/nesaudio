"""
Main Textual application for NESAUDIO
"""

from pathlib import Path
import time
from typing import Dict, List, Optional, Tuple

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.timer import Timer
from textual.widgets import Footer, Header, Label

from ..audio.engine import AudioEngine
from ..config import (
    COLOR_ACCENT,
    COLOR_DMC,
    COLOR_NOISE,
    COLOR_PULSE1,
    COLOR_PULSE2,
    COLOR_TRIANGLE,
    NES_PULSE_DUTY_CYCLES,
    SPECTRUM_BINS,
    UI_UPDATE_FPS,
)
from ..music.library import list_songs
from ..music.pitch import hz_to_pitch, pitch_to_hz
from ..music.player import MusicPlayer
from ..presets.effects import PresetManager
from .screens.help_screen import HelpScreen
from .screens.sequencer_screen import StepSequencerScreen
from .screens.song_browser import SongBrowserScreen
from .themes import THEME_ORDER, THEMES
from .widgets.channel_control import ChannelControlWidget, ChannelSelected
from .widgets.keyboard import KeyboardWidget
from .widgets.oscilloscope import OscilloscopeWidget
from .widgets.piano_roll import PianoRollWidget
from .widgets.sfx_pad import SFXPadWidget, TransportAction
from .widgets.spectrum import SpectrumWidget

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
    Screen.theme-famicom #info-container {{
        border: solid #f0c040;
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
    Screen.theme-dmg #keyboard-container,
    Screen.theme-dmg #info-container {{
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
        height: 100%;
    }}

    #left-panel {{
        width: 32;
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
        min-height: 9;
        border: solid {COLOR_PULSE2};
        padding: 0 1;
        margin-bottom: 1;
    }}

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
        height: 4;
        border: solid {COLOR_NOISE};
        padding: 0 1;
    }}

    #sfx-pad-container {{
        height: 3;
        margin-bottom: 1;
    }}

    #keyboard-container {{
        height: 7;
        border: solid {COLOR_TRIANGLE};
        padding: 0 1;
    }}

    #info-container {{
        height: 3;
        border: solid {COLOR_DMC};
        padding: 0 1;
    }}

    .channel-widget {{
        height: 5;
        margin-bottom: 1;
        padding: 0 1;
        border: solid #3b6ea5;
    }}

    .channel-widget.selected {{
        border: heavy {COLOR_ACCENT};
    }}
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("escape", "quit", "Quit"),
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
        Binding("left", "seek_backward", "Seek-", priority=True),
        Binding("right", "seek_forward", "Seek+", priority=True),
        Binding("tab", "toggle_loop", "Loop", priority=True),
        ("i", "open_sequencer", "Seq"),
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
                 start_audio: bool = True):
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

        # Widgets
        self.viz_header: Optional[Label] = None
        self.spectrum_widget: Optional[SpectrumWidget] = None
        self.oscilloscope_widget: Optional[OscilloscopeWidget] = None
        self.piano_roll_widget: Optional[PianoRollWidget] = None
        self.keyboard_widget: Optional[KeyboardWidget] = None
        self.channel_widgets: Dict[str, ChannelControlWidget] = {}
        self.transport_label: Optional[Label] = None
        self.info_label: Optional[Label] = None

    def compose(self) -> ComposeResult:
        """Create UI layout."""
        yield Header()

        with Container(id="main-container"):
            with Horizontal():
                # Left panel - Channel controls with VU meters
                with VerticalScroll(id="left-panel"):
                    yield Label("🎵 CHANNELS (1-5)", classes="section-title")
                    for key, title in _CHANNEL_LABELS:
                        classes = "channel-widget selected" if key == self.current_channel else "channel-widget"
                        widget = ChannelControlWidget(title, channel_key=key, classes=classes)
                        self.channel_widgets[key] = widget
                        yield widget

                # Right panel - Visualizer, transport, clickable pad, keyboard, info
                with Vertical(id="right-panel"):
                    with Container(id="viz-container"):
                        self.viz_header = Label("📊 VISUALIZER: SPECTRUM  [F8: Switch | F7: Theme]", markup=False)
                        yield self.viz_header
                        with Horizontal(id="viz-body"):
                            self.spectrum_widget = SpectrumWidget(bins=SPECTRUM_BINS)
                            yield self.spectrum_widget
                            self.oscilloscope_widget = OscilloscopeWidget()
                            yield self.oscilloscope_widget
                            self.piano_roll_widget = PianoRollWidget()
                            yield self.piano_roll_widget

                    with Container(id="transport-container"):
                        self.transport_label = Label(
                            "▶ Live Mode | Press B to browse .nau songs | Master: 70%",
                            markup=False,
                        )
                        yield self.transport_label

                    with Container(id="sfx-pad-container"):
                        yield SFXPadWidget()

                    with Container(id="keyboard-container"):
                        self.keyboard_widget = KeyboardWidget()
                        yield self.keyboard_widget

                    with Container(id="info-container"):
                        self.info_label = Label("🎹 NESAUDIO v1.0 - Live Mode", markup=False)
                        yield self.info_label

        yield Footer()

    def on_mount(self) -> None:
        """Initialize audio engine, playlist, visualizer mode, and theme."""
        if self.audio_engine is None:
            self.audio_engine = AudioEngine()

        self.music_player = MusicPlayer(self.audio_engine)
        self.preset_manager = PresetManager(self.audio_engine)
        self._playlist = list_songs()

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
        self.update_info(
            f"{audio_status} | Oct: {self.current_octave} | Ch: {self.current_channel.upper()} | Press ? for Help"
        )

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
        if self.oscilloscope_widget:
            self.oscilloscope_widget.display = mode in ("oscilloscope", "split")
        if self.piano_roll_widget:
            self.piano_roll_widget.display = mode == "piano_roll"

        labels = {
            "spectrum": "SPECTRUM ANALYZER",
            "oscilloscope": "BRAILLE OSCILLOSCOPE",
            "piano_roll": "LIVE PIANO ROLL",
            "split": "SPLIT (SPECTRUM + OSCILLOSCOPE)",
        }
        if self.viz_header:
            theme_lbl = THEMES.get(self.theme_name, THEMES["nes"]).label
            self.viz_header.update(
                f"📊 {labels.get(mode, mode.upper())}  |  Skin: {theme_lbl}  [F8: Viz | F7: Skin]"
            )

    def _refresh_selection_styles(self) -> None:
        for name, widget in self.channel_widgets.items():
            if name == self.current_channel:
                widget.add_class("selected")
            else:
                widget.remove_class("selected")
        if self.keyboard_widget:
            self.keyboard_widget.set_channel_mode(self.current_channel)
            self.keyboard_widget.set_poly_mode(self.poly_mode)

    def update_display(self):
        """Refresh visualizers, VU meters, auto-lit keyboard, and music transport."""
        if not self.audio_engine:
            return

        if self.spectrum_widget and self.spectrum_widget.display:
            spectrum_data = self.audio_engine.get_spectrum_data(SPECTRUM_BINS)
            self.spectrum_widget.update_spectrum(spectrum_data)

        if self.oscilloscope_widget and self.oscilloscope_widget.display:
            wave = self.audio_engine.get_waveform_data(256)
            self.oscilloscope_widget.update_waveform(wave)

        states = self.audio_engine.get_channel_states()
        for name, widget in self.channel_widgets.items():
            st = states.get(name)
            if st is not None:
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

        if self.piano_roll_widget and self.piano_roll_widget.display:
            self.piano_roll_widget.update_state(song_time, playing_song, states)

        # Auto-light keyboard keys to match notes currently playing during .nau playback!
        if self.keyboard_widget:
            if playing_song:
                theme = THEMES.get(self.theme_name, THEMES["nes"])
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
        if not self.transport_label or not self.audio_engine:
            return

        master_pct = int(round(self.audio_engine.get_master_volume() * 100))
        region = self.audio_engine.get_region().upper()
        speed = self.audio_engine.get_playback_speed()
        tri_hw = " TRI:HW" if self.audio_engine.get_authentic_triangle() else ""
        loop_badge = " [LOOP]" if self.loop_song else ""

        if self.music_player and self.music_player.current_song:
            info = self.music_player.get_song_info()
            playing = self.music_player.is_playing()
            paused = self.music_player.is_paused()
            state_str = "⏸ PAUSED" if paused else ("▶ PLAYING" if playing else "■ STOPPED")
            cur = self.music_player.get_current_time()
            dur = self.music_player.get_duration()
            progress = self.music_player.get_progress()
            bar_len = 22
            filled = int(round(bar_len * progress))
            bar = "█" * filled + "░" * (bar_len - filled)
            self.transport_label.update(
                f"{state_str}{loop_badge}: {info['title']} — {info['composer']}\n"
                f"[{bar}] {cur:5.1f}s/{dur:5.1f}s | {speed:.2f}x | {region}{tri_hw} | MVol:{master_pct:3d}%"
            )
        else:
            mode_lbl = {"mono": "MONO", "poly": "POLY-3", "arp": "ARP 60Hz"}.get(
                self.poly_mode, self.poly_mode.upper()
            )
            self.transport_label.update(
                f"🎹 Live Mode{loop_badge} [{mode_lbl}] — Press B for Songs ({len(self._playlist)}) or I for Sequencer\n"
                f"Region: {region}{tri_hw} | Speed: {speed:.2f}x | Master: {master_pct:3d}%  ([ / ] to adjust)"
            )

    def update_info(self, message: str):
        """Update info status line."""
        if self.info_label:
            rec_status = " [●REC]" if self.is_recording else ""
            self.info_label.update(f"{message}{rec_status}")

    def on_channel_selected(self, message: ChannelSelected) -> None:
        self.action_select_channel(message.channel_key)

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
        now = time.monotonic()
        prev = self.pressed_keys.get(key)
        prev_count = prev[2] if prev else 0

        if ch_name == "noise":
            period = KEY_TO_NOISE_PERIOD[key]
            self.audio_engine.noise_on(period)
            self.pressed_keys[key] = (ch_name, now, prev_count + 1, float(period))
            status_msg = f"Playing: Noise period {period} | Channel: NOISE"
        elif ch_name == "dmc":
            self.audio_engine.dmc_on()
            self.pressed_keys[key] = (ch_name, now, prev_count + 1, 0.0)
            status_msg = "Triggered: DMC sample"
        else:
            note_name = KEY_TO_NOTE[key]
            octave = self.current_octave + (1 if key in ("k", "l", "o", "p") else 0)
            pitch = f"{note_name}{octave}"
            frequency = pitch_to_hz(pitch)

            if self.poly_mode == "poly":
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
        if self.audio_engine:
            self.audio_engine.set_arp_notes(self.current_channel, [])
        if not self.pressed_keys:
            return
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
            if self.poly_mode == "arp":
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

    def action_open_song_browser(self):
        self._playlist = list_songs()
        self.push_screen(SongBrowserScreen(self._playlist), self._on_song_chosen)

    def _on_song_chosen(self, path: Optional[Path]) -> None:
        if path is None or not self.music_player:
            return
        try:
            self._release_all_live_keys()
            self.music_player.load(str(path))
            self.music_player.play(loop=self.loop_song)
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
            self.update_info(f"Failed to load {path.name}: {e}")

    def action_prev_song(self):
        if not self._playlist:
            self._playlist = list_songs()
        if not self._playlist:
            self.update_info("No songs found in music/")
            return
        self._playlist_idx = (self._playlist_idx - 1) % len(self._playlist)
        self._on_song_chosen(self._playlist[self._playlist_idx])

    def action_next_song(self):
        if not self._playlist:
            self._playlist = list_songs()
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
            self.update_info(f"Playing song: {self.music_player.current_song.title}")

    def action_stop_playback(self):
        if self.music_player and self.music_player.is_playing():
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

    def action_open_sequencer(self):
        self._release_all_live_keys()
        if self.music_player and self.music_player.is_playing():
            self.music_player.stop()
        self.push_screen(
            StepSequencerScreen(audio_engine=self.audio_engine),
            self._on_sequencer_saved,
        )

    def _on_sequencer_saved(self, saved_path: Optional[Path]) -> None:
        if saved_path is not None:
            self._playlist = list_songs()
            self._on_song_chosen(saved_path)

    def action_open_help(self):
        self.push_screen(HelpScreen())

    def action_toggle_recording(self):
        if not self.audio_engine:
            return

        if self.is_recording:
            filepath = self.audio_engine.stop_recording()
            self.is_recording = False
            self.update_info(f"Recording saved: {filepath}")
        else:
            self.audio_engine.start_recording()
            self.is_recording = True
            self.update_info("Recording started...")

    def action_trigger_effect(self, effect_name: str):
        if self.preset_manager:
            if self.preset_manager.trigger(effect_name):
                self.update_info(f"Effect: {effect_name}")

    def on_unmount(self) -> None:
        self._release_all_live_keys()
        if self.audio_engine:
            self.audio_engine.stop()
