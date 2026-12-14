"""
.nau file parser for NES audio files (YAML format)
"""

import base64
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

from .instruments import PRESETS, Instrument
from .pitch import pitch_to_hz
from .tracker import expand_tracker


@dataclass
class Note:
    """Represents a single pitched note."""
    time: float  # Start time in seconds
    pitch: Union[str, float]  # Pitch notation, Hz, or "REST"
    duration: float  # Duration in seconds
    volume: float = 1.0  # Note volume multiplier (0.0 to 1.0)
    frequency: float = 0.0  # Calculated frequency in Hz
    duty_cycle: Optional[float] = None  # Optional per-note pulse duty override
    decay: Optional[float] = None  # Optional volume decay time in seconds
    slide_to: Optional[Union[str, float]] = None  # Optional target pitch for pitch slide
    slide_frequency: float = 0.0  # Calculated slide target frequency in Hz
    vibrato_depth: float = 0.0  # Vibrato depth in semitones
    vibrato_rate: float = 0.0  # Vibrato rate in Hz
    legato: bool = False  # If True, skip re-articulation gap from previous note
    instrument: str = ""
    vibrato_delay: float = 0.0

    def __post_init__(self):
        if self.frequency == 0.0:
            self.frequency = pitch_to_hz(self.pitch)
        if self.slide_to is not None and self.slide_frequency == 0.0:
            self.slide_frequency = pitch_to_hz(self.slide_to)
        _validate_finite_non_negative(self.frequency, "pitch")
        _validate_finite_non_negative(self.slide_frequency, "slide_to")


@dataclass
class NoiseNote:
    """Represents a noise channel note."""
    time: float
    period: int  # 0-15
    duration: float
    volume: float = 1.0
    mode: Optional[str] = None  # Optional per-note override: "random" or "periodic"
    decay: Optional[float] = None  # Optional volume decay time in seconds


@dataclass
class DMCSample:
    """Represents a DMC sample playback event."""
    time: float
    sample_id: str
    duration: float
    volume: float = 1.0


@dataclass
class SampleDefinition:
    """Parsed DMC sample payload (raw PCM floats or 1-bit DPCM bytes)."""
    data: List[float] = field(default_factory=list)
    dpcm_bytes: Optional[bytes] = None
    rate_index: int = 15
    initial_level: int = 64


@dataclass
class ChannelData:
    """Data for a single channel."""
    enabled: bool = True
    volume: float = 0.8
    duty_cycle: float = 0.5  # For pulse channels
    mode: str = "random"  # For noise channel
    notes: List[Note] = field(default_factory=list)
    noise_notes: List[NoiseNote] = field(default_factory=list)
    dmc_samples: List[DMCSample] = field(default_factory=list)


@dataclass
class Song:
    """Complete song data."""
    title: str = "Untitled"
    composer: str = "Unknown"
    tempo: float = 120
    time_signature: str = "4/4"
    duration: float = 0.0
    loop_start: Optional[float] = None  # Optional loop-start time in seconds
    region: str = "ntsc"  # "ntsc" or "pal"
    channels: Dict[str, ChannelData] = field(default_factory=dict)
    samples: Dict[str, Any] = field(default_factory=dict)
    genre: str = ""
    sections: list[tuple[float, str]] = field(default_factory=list)
    instruments: dict[str, Instrument] = field(default_factory=lambda: dict(PRESETS))
    tracker: Optional[dict] = None

    def __post_init__(self):
        if self.duration == 0.0:
            self.duration = self.compute_duration()

    def compute_duration(self) -> float:
        """Return the latest note/sample end time across all channels."""
        max_time = 0.0
        for channel_data in self.channels.values():
            for note in channel_data.notes:
                max_time = max(max_time, note.time + note.duration)
            for noise_note in channel_data.noise_notes:
                max_time = max(max_time, noise_note.time + noise_note.duration)
            for sample in channel_data.dmc_samples:
                max_time = max(max_time, sample.time + sample.duration)
        return max_time


def _validate_finite_non_negative(value: float, field_name: str) -> float:
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{field_name} must be a finite non-negative number, got {value!r}")
    return value


class NAUParser:
    """Parser for .nau files (YAML format)."""

    def parse(self, filepath: str) -> Song:
        """
        Parse a .nau file.

        Args:
            filepath: Path to .nau file

        Returns:
            Song object

        Raises:
            FileNotFoundError: If file doesn't exist
            ValueError: If file format is invalid
        """
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        with open(path, 'r', encoding='utf-8') as f:
            try:
                data = yaml.safe_load(f)
            except yaml.YAMLError as e:
                raise ValueError(f"Invalid YAML format: {e}") from e

        return self.parse_data(data)

    def parse_data(self, data: Any) -> Song:
        """Parse song data from a YAML-loaded mapping."""
        if not isinstance(data, dict):
            raise ValueError("Invalid .nau file: top-level YAML value must be a mapping")

        raw_tempo = data.get('tempo', 120)
        try:
            tempo = float(raw_tempo)
        except (TypeError, ValueError) as e:
            raise ValueError(f"Invalid tempo: {raw_tempo!r}") from e
        if not math.isfinite(tempo) or tempo <= 0:
            raise ValueError(f"tempo must be positive, got {tempo!r}")

        seconds_per_beat = 60.0 / tempo
        if "tracker" in data:
            if "channels" in data:
                raise ValueError("Use either tracker or channels, not both")
            data = {**expand_tracker(data["tracker"], tempo), **data}

        instruments = dict(PRESETS)
        patches = data.get("instruments", {})
        if not isinstance(patches, dict):
            raise ValueError("instruments must be a mapping")
        for name, params in patches.items():
            instruments[str(name)] = Instrument.parse(params)

        sections = []
        raw_sections = data.get("sections", [])
        if not isinstance(raw_sections, list):
            raise ValueError("sections must be a list")
        for section in raw_sections:
            if not isinstance(section, dict) or not section.get("name"):
                raise ValueError("Each section needs a name and time or beat")
            start = _validate_finite_non_negative(
                self._resolve_time(section, seconds_per_beat), "section time"
            )
            sections.append((start, str(section["name"])))

        raw_duration = data.get('duration', 0.0)
        try:
            duration = _validate_finite_non_negative(float(raw_duration), "duration")
        except (TypeError, ValueError) as e:
            raise ValueError(f"Invalid duration: {raw_duration!r}") from e

        region = str(data.get('region', 'ntsc')).lower()
        if region not in ('ntsc', 'pal'):
            raise ValueError(f"Invalid region: {region!r} (expected 'ntsc' or 'pal')")

        loop_start: Optional[float] = None
        if 'loop_start' in data and data['loop_start'] is not None:
            loop_start = _validate_finite_non_negative(float(data['loop_start']), "loop_start")
        elif 'loop_start_beat' in data and data['loop_start_beat'] is not None:
            loop_start = _validate_finite_non_negative(
                float(data['loop_start_beat']) * seconds_per_beat, "loop_start_beat"
            )

        samples = {}
        if 'samples' in data and data['samples'] is not None:
            if not isinstance(data['samples'], dict):
                raise ValueError("'samples' must be a mapping")
            samples = self._parse_samples(data['samples'])

        channels: Dict[str, ChannelData] = {}
        if 'channels' in data and data['channels'] is not None:
            channels_data = data['channels']
            if not isinstance(channels_data, dict):
                raise ValueError("'channels' must be a mapping")

            for channel_name in ['pulse1', 'pulse2', 'triangle', 'noise', 'dmc']:
                if channel_name in channels_data and channels_data[channel_name] is not None:
                    ch_dict = channels_data[channel_name]
                    if not isinstance(ch_dict, dict):
                        raise ValueError(f"Channel '{channel_name}' must be a mapping")
                    channels[channel_name] = self._parse_channel(
                        ch_dict, channel_name, seconds_per_beat
                    )
                    for note in channels[channel_name].notes:
                        if note.instrument and note.instrument not in instruments:
                            raise ValueError(f"Unknown {channel_name} instrument: {note.instrument}")

        song = Song(
            title=str(data.get('title', 'Untitled')),
            composer=str(data.get('composer', 'Unknown')),
            tempo=int(tempo) if tempo.is_integer() else tempo,
            time_signature=str(data.get('time_signature', '4/4')),
            duration=duration,
            loop_start=loop_start,
            region=region,
            channels=channels,
            samples=samples,
            genre=str(data.get("genre", "")),
            sections=sorted(sections),
            instruments=instruments,
            tracker=data.get("tracker"),
        )

        if song.loop_start is not None and song.duration > 0 and song.loop_start >= song.duration:
            raise ValueError(
                f"loop_start ({song.loop_start}s) must be less than song duration ({song.duration}s)"
            )

        return song

    _parse_song_data = parse_data

    def _parse_channel(self, channel_data: Dict[str, Any], channel_name: str,
                       seconds_per_beat: float = 0.5) -> ChannelData:
        """Parse channel data.

        Note timing may be given either in seconds (``time``/``duration``) or on
        the tempo grid in beats (``beat``/``beats``); the two forms may be mixed
        freely and beat values are converted using ``seconds_per_beat``.
        """
        vol = float(channel_data.get('volume', 0.8))
        if not math.isfinite(vol) or not (0.0 <= vol <= 1.0):
            raise ValueError(f"Channel '{channel_name}' volume must be in [0.0, 1.0], got {vol!r}")

        channel = ChannelData(
            enabled=bool(channel_data.get('enabled', True)),
            volume=vol,
        )

        if 'duty_cycle' in channel_data:
            channel.duty_cycle = float(channel_data['duty_cycle'])

        if 'mode' in channel_data:
            mode = str(channel_data['mode'])
            if mode not in ('random', 'periodic'):
                raise ValueError(f"Invalid noise mode: {mode!r} (expected 'random' or 'periodic')")
            channel.mode = mode

        raw_notes = channel_data.get('notes') or []
        if not isinstance(raw_notes, list):
            raise ValueError(f"Channel '{channel_name}' notes must be a list")

        if channel_name in ('pulse1', 'pulse2', 'triangle'):
            for note_data in raw_notes:
                if not isinstance(note_data, dict):
                    raise ValueError(f"Each note in '{channel_name}' must be a mapping")
                start = _validate_finite_non_negative(
                    self._resolve_time(note_data, seconds_per_beat), "note time"
                )
                dur = _validate_finite_non_negative(
                    self._resolve_duration(note_data, seconds_per_beat, 0.5), "note duration"
                )
                decay = note_data.get('decay')
                if decay is not None:
                    decay = _validate_finite_non_negative(float(decay), "note decay")
                duty = note_data.get('duty_cycle')
                note = Note(
                    time=start,
                    pitch=note_data.get('pitch', 'C4'),
                    duration=dur,
                    volume=_validate_finite_non_negative(
                        float(note_data.get('volume', 1.0)), f"{channel_name} note volume"
                    ),
                    duty_cycle=float(duty) if duty is not None else None,
                    decay=decay,
                    slide_to=note_data.get('slide_to'),
                    vibrato_depth=_validate_finite_non_negative(
                        float(note_data.get('vibrato_depth', 0.0)), "vibrato_depth"
                    ),
                    vibrato_rate=_validate_finite_non_negative(
                        float(note_data.get('vibrato_rate', 0.0)), "vibrato_rate"
                    ),
                    vibrato_delay=_validate_finite_non_negative(
                        float(note_data.get('vibrato_delay', 0.0)), "vibrato_delay"
                    ),
                    instrument=str(note_data.get("instrument", channel_data.get("instrument", ""))),
                    legato=bool(note_data.get('legato', False)),
                )
                if note.vibrato_depth > 24:
                    raise ValueError("vibrato_depth cannot exceed 24 semitones")
                channel.notes.append(note)

        if channel_name == 'noise':
            for note_data in raw_notes:
                if not isinstance(note_data, dict):
                    raise ValueError("Each note in 'noise' must be a mapping")
                start = _validate_finite_non_negative(
                    self._resolve_time(note_data, seconds_per_beat), "noise time"
                )
                dur = _validate_finite_non_negative(
                    self._resolve_duration(note_data, seconds_per_beat, 0.1), "noise duration"
                )
                period = int(note_data.get('period', 8))
                if not (0 <= period <= 15):
                    raise ValueError(f"Noise period must be in 0..15, got {period}")
                note_mode = note_data.get('mode')
                if note_mode is not None and note_mode not in ('random', 'periodic'):
                    raise ValueError(f"Invalid noise note mode: {note_mode!r}")
                decay = note_data.get('decay')
                if decay is not None:
                    decay = _validate_finite_non_negative(float(decay), "noise decay")
                noise_note = NoiseNote(
                    time=start,
                    period=period,
                    duration=dur,
                    volume=_validate_finite_non_negative(
                        float(note_data.get('volume', 1.0)), "noise note volume"
                    ),
                    mode=note_mode,
                    decay=decay,
                )
                channel.noise_notes.append(noise_note)

        if channel_name == 'dmc':
            raw_samples = channel_data.get('samples') or []
            if not isinstance(raw_samples, list):
                raise ValueError("Channel 'dmc' samples must be a list")
            for sample_data in raw_samples:
                if not isinstance(sample_data, dict):
                    raise ValueError("Each entry in 'dmc.samples' must be a mapping")
                start = _validate_finite_non_negative(
                    self._resolve_time(sample_data, seconds_per_beat), "dmc time"
                )
                dur = _validate_finite_non_negative(
                    self._resolve_duration(sample_data, seconds_per_beat, 0.2), "dmc duration"
                )
                dmc_sample = DMCSample(
                    time=start,
                    sample_id=str(sample_data.get('sample_id', 'default')),
                    duration=dur,
                    volume=_validate_finite_non_negative(
                        float(sample_data.get('volume', 1.0)), "dmc sample volume"
                    ),
                )
                channel.dmc_samples.append(dmc_sample)

        return channel

    @staticmethod
    def _resolve_time(event: Dict[str, Any], seconds_per_beat: float) -> float:
        """Return an event start time in seconds from ``time`` or ``beat``."""
        if 'time' in event:
            return float(event['time'])
        if 'beat' in event:
            return float(event['beat']) * seconds_per_beat
        return 0.0

    @staticmethod
    def _resolve_duration(event: Dict[str, Any], seconds_per_beat: float,
                          default: float) -> float:
        """Return an event duration in seconds from ``duration`` or ``beats``."""
        if 'duration' in event:
            return float(event['duration'])
        if 'beats' in event:
            return float(event['beats']) * seconds_per_beat
        return default

    def _parse_samples(self, samples_data: Dict[str, Any]) -> Dict[str, Any]:
        """Parse sample definitions (PCM float lists or base64/byte DPCM data)."""
        samples: Dict[str, Any] = {}
        for sample_id, sample_data in samples_data.items():
            sid = str(sample_id)
            if isinstance(sample_data, dict):
                if 'dpcm' in sample_data:
                    raw = sample_data['dpcm']
                    if isinstance(raw, str):
                        dpcm_bytes = base64.b64decode(raw)
                    elif isinstance(raw, list):
                        dpcm_bytes = bytes(int(b) & 0xFF for b in raw)
                    elif isinstance(raw, (bytes, bytearray)):
                        dpcm_bytes = bytes(raw)
                    else:
                        raise ValueError(f"Unsupported dpcm format for sample '{sid}'")
                    samples[sid] = SampleDefinition(
                        dpcm_bytes=dpcm_bytes,
                        rate_index=int(sample_data.get('rate_index', 15)),
                        initial_level=int(sample_data.get('initial_level', 64)),
                    )
                elif 'data' in sample_data:
                    samples[sid] = [float(x) for x in sample_data['data']]
            elif isinstance(sample_data, list):
                samples[sid] = [float(x) for x in sample_data]
            else:
                raise ValueError(f"Invalid sample definition for '{sid}'")
        return samples


def validate_nau_file(filepath: str) -> tuple[bool, Optional[str]]:
    """
    Parse and validate a .nau file, returning ``(is_valid, error_message)``.
    """
    try:
        parser = NAUParser()
        parser.parse(filepath)
        return True, None
    except Exception as e:
        return False, str(e)
