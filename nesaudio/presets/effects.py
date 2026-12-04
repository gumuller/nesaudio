"""
Preset NES sound effects driven by the sample-accurate audio engine SFX scheduler.

No background threads or wall-clock ``time.sleep`` loops are spawned: every
effect schedules deterministic :class:`~nesaudio.audio.scheduler.SFXStep`
events directly inside the audio callback (using the hardware sweep unit and
stepped decay envelopes) and automatically restores each channel's user
settings once complete.
"""

import logging
from typing import Callable, List, Optional

from ..audio.scheduler import SFXStep

logger = logging.getLogger(__name__)


class SoundEffect:
    """Represents a sound effect that can be triggered."""

    def __init__(self, name: str, trigger_func: Callable):
        self.name = name
        self.trigger_func = trigger_func

    def trigger(self, audio_engine):
        """Trigger the sound effect on the audio engine."""
        self.trigger_func(audio_engine)


def jump_effect(audio_engine):
    """Classic jump sound — rising tone using the authentic 2A03 pulse sweep unit."""
    steps: List[SFXStep] = [
        SFXStep(
            time_offset=0.0,
            channel="pulse1",
            kind="note_on",
            frequency=220.0,
            volume=0.65,
            duty_cycle=0.125,
            decay=0.18,
        ),
        SFXStep(
            time_offset=0.0,
            channel="pulse1",
            kind="sfx_sweep",
            sweep_period=0,
            sweep_negate=True,  # decreasing timer -> rising pitch
            sweep_shift=4,
        ),
        SFXStep(time_offset=0.16, channel="pulse1", kind="note_off"),
    ]
    audio_engine.trigger_sfx(steps)


def coin_effect(audio_engine):
    """Coin pickup sound — crisp B5 -> E6 dual-tone chime with decay."""
    steps: List[SFXStep] = [
        SFXStep(
            time_offset=0.0,
            channel="pulse1",
            kind="note_on",
            frequency=987.77,  # B5
            volume=0.75,
            duty_cycle=0.5,
        ),
        SFXStep(
            time_offset=0.08,
            channel="pulse1",
            kind="note_on",
            frequency=1318.51,  # E6
            volume=0.75,
            duty_cycle=0.5,
            decay=0.35,
        ),
        SFXStep(time_offset=0.38, channel="pulse1", kind="note_off"),
    ]
    audio_engine.trigger_sfx(steps)


def powerup_effect(audio_engine):
    """Power-up sound — fast ascending major arpeggio."""
    frequencies = [261.63, 329.63, 392.00, 329.63, 392.00, 523.25, 392.00, 523.25, 659.25]
    step_dur = 0.055
    steps: List[SFXStep] = [
        SFXStep(
            time_offset=i * step_dur,
            channel="pulse1",
            kind="note_on",
            frequency=freq,
            volume=0.8,
            duty_cycle=0.25,
        )
        for i, freq in enumerate(frequencies)
    ]
    steps.append(
        SFXStep(time_offset=len(frequencies) * step_dur, channel="pulse1", kind="note_off")
    )
    audio_engine.trigger_sfx(steps)


def shoot_effect(audio_engine):
    """Shoot sound — crisp decaying high-pitched noise burst."""
    steps: List[SFXStep] = [
        SFXStep(
            time_offset=0.0,
            channel="noise",
            kind="noise_on",
            volume=0.6,
            mode="random",
            period=2,
            duration=0.09,
            decay=0.09,
        ),
    ]
    audio_engine.trigger_sfx(steps)


def hit_effect(audio_engine):
    """Hit/damage sound — tonal periodic noise impact with decay."""
    steps: List[SFXStep] = [
        SFXStep(
            time_offset=0.0,
            channel="noise",
            kind="noise_on",
            volume=0.75,
            mode="periodic",
            period=10,
            duration=0.16,
            decay=0.16,
        ),
    ]
    audio_engine.trigger_sfx(steps)


def explosion_effect(audio_engine):
    """Explosion sound — descending noise period sweep with decaying rumble."""
    steps: List[SFXStep] = []
    step_dur = 0.03
    for i, period in enumerate(range(2, 16)):
        vol = max(0.15, 0.85 * (1.0 - i / 16.0))
        steps.append(
            SFXStep(
                time_offset=i * step_dur,
                channel="noise",
                kind="noise_on",
                volume=vol,
                mode="random",
                period=period,
                duration=step_dur + 0.01,
            )
        )
    steps.append(
        SFXStep(time_offset=14 * step_dur + 0.02, channel="noise", kind="note_off")
    )
    audio_engine.trigger_sfx(steps)


# Registry of all sound effects
EFFECTS = {
    'jump': SoundEffect('Jump', jump_effect),
    'coin': SoundEffect('Coin', coin_effect),
    'powerup': SoundEffect('Power-up', powerup_effect),
    'shoot': SoundEffect('Shoot', shoot_effect),
    'hit': SoundEffect('Hit', hit_effect),
    'explosion': SoundEffect('Explosion', explosion_effect),
}


class PresetManager:
    """Manages preset sound effects."""

    def __init__(self, audio_engine):
        self.audio_engine = audio_engine
        self.effects = EFFECTS

    def trigger(self, effect_name: str) -> bool:
        """
        Trigger a sound effect by name.

        Args:
            effect_name: Name of the effect (e.g., 'jump', 'coin')

        Returns:
            True if triggered, False if unknown.
        """
        key = effect_name.lower()
        if key in self.effects:
            self.effects[key].trigger(self.audio_engine)
            return True
        logger.warning("Unknown sound effect: %s", effect_name)
        return False

    def get_effect_names(self) -> list[str]:
        """Get list of available effect names."""
        return list(self.effects.keys())

    def get_effect(self, name: str) -> Optional[SoundEffect]:
        """Get a sound effect by name."""
        return self.effects.get(name.lower())
