"""
Unit tests for SpectrumAnalyzer, Mixer, Recorder, WAV I/O, and channel DSP features.
"""

import wave

import numpy as np
import pytest

from nesaudio.audio import apu
from nesaudio.audio.channels import (
    DMCChannel,
    NoiseChannel,
    PulseChannel,
    TriangleChannel,
)
from nesaudio.audio.mixer import Mixer, _soft_limit
from nesaudio.audio.recorder import Recorder
from nesaudio.audio.spectrum import SpectrumAnalyzer
from nesaudio.audio.wav_io import float32_to_pcm16, write_wav


# --- SpectrumAnalyzer -------------------------------------------------------


def test_spectrum_sizes_and_frequency_bins_no_index_error():
    sa = SpectrumAnalyzer(sample_rate=44100, fft_size=1024)
    assert len(sa.spectrum) == 513
    assert len(sa.smoothed_spectrum) == 513

    # Must not raise IndexError before or after update().
    freqs_before = sa.get_frequency_bins(32)
    assert len(freqs_before) == 32
    assert np.all(np.diff(freqs_before) > 0)

    t = np.arange(1024, dtype=np.float32) / 44100.0
    sa.update(np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32))

    freqs_after = sa.get_frequency_bins(32)
    assert np.array_equal(freqs_before, freqs_after)

    bins = sa.get_spectrum(32)
    assert bins.shape == (32,)
    assert float(bins.min()) >= 0.0 and float(bins.max()) <= 1.0
    assert abs(sa.get_peak_frequency() - 440.0) < 50.0


def test_spectrum_low_bins_not_collapsed():
    sa = SpectrumAnalyzer(sample_rate=44100, fft_size=1024)
    # 86 Hz sine sits near bin 2 (first low-frequency bins).
    t = np.arange(2048, dtype=np.float32) / 44100.0
    sa.update(np.sin(2.0 * np.pi * 86.0 * t).astype(np.float32))
    bins = sa.get_spectrum(32, use_smoothed=False)
    # Leftmost region must register non-zero energy instead of dead 0 bars.
    assert float(bins[:3].max()) > 0.3


# --- Mixer ------------------------------------------------------------------


def test_mixer_empty_mismatch_and_soft_limit():
    mixer = Mixer(master_volume=1.0, sample_rate=44100, soft_limit=True)
    assert len(mixer.mix([])) == 0

    # Soft limiter is transparent below 0.85 and smoothly bounded under 1.0 above.
    low = np.array([-0.8, 0.0, 0.5, 0.85], dtype=np.float64)
    assert np.allclose(_soft_limit(low), low)
    hot = np.array([-3.0, 1.05, 4.0], dtype=np.float64)
    limited = _soft_limit(hot)
    assert np.all(np.abs(limited) <= 1.0)
    assert np.all(np.abs(limited) > 0.85)
    assert limited[1] < 1.0

    # Mismatched channel lengths pad cleanly without crashing.
    out = mixer.mix([np.full(10, 15.0), np.full(20, 10.0)], ["pulse1", "pulse2"])
    assert len(out) == 20
    assert out.dtype == np.float32
    assert float(np.max(np.abs(out))) <= 1.0

    # Reset clears filter memory so silence outputs exact zero.
    mixer.reset()
    silent = mixer.mix([np.zeros(64, dtype=np.float32)], ["pulse1"])
    assert float(np.max(np.abs(silent))) == 0.0


# --- Recorder & WAV I/O -----------------------------------------------------


def test_recorder_lazy_dir_and_clipping(tmp_path):
    rec_dir = tmp_path / "never_created_until_save"
    rec = Recorder(sample_rate=44100, output_dir=str(rec_dir))
    assert not rec_dir.exists()

    rec.start("clip_test.wav")
    # Values outside [-1, 1] must clip cleanly instead of wrapping int16.
    rec.write(np.array([2.5, -2.5, 0.0, 0.5], dtype=np.float32))
    assert abs(rec.get_duration() - 4 / 44100) < 1e-9

    path = rec.stop()
    assert path is not None and rec_dir.exists()
    with wave.open(path, "rb") as w:
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getframerate() == 44100
        pcm = np.frombuffer(w.readframes(4), dtype="<i2")
    assert pcm[0] == 32767
    assert pcm[1] == -32767
    assert pcm[2] == 0


def test_recorder_cancel_and_detach(tmp_path):
    rec = Recorder(sample_rate=44100, output_dir=str(tmp_path))
    rec.start("cancelled.wav")
    rec.write(np.ones(100, dtype=np.float32))
    rec.cancel()
    assert not rec.is_recording
    assert rec.get_duration() == 0.0
    assert rec.stop() is None

    rec.start("detached.wav")
    rec.write(np.full(200, 0.25, dtype=np.float32))
    detached = rec.detach_recording()
    assert not rec.is_recording
    assert rec.get_duration() == 0.0
    saved = rec.save_detached(detached)
    assert saved is not None and (tmp_path / "detached.wav").exists()


def test_write_wav_clips_extremes(tmp_path):
    pcm = float32_to_pcm16(np.array([10.0, -10.0, 0.0], dtype=np.float32))
    assert list(pcm) == [32767, -32767, 0]
    out = write_wav(tmp_path / "out.wav", np.zeros(32, dtype=np.float32), 22050)
    with wave.open(out, "rb") as w:
        assert w.getframerate() == 22050
        assert w.getnframes() == 32


# --- Channel DSP & Hardware Features ----------------------------------------


def test_disable_channel_clears_active():
    ch = PulseChannel(44100)
    ch.set_frequency(440.0)
    assert ch.active
    ch.set_enabled(False)
    assert not ch.active
    assert float(np.max(np.abs(ch.generate(128)))) == 0.0


def test_pulse_decay_and_sweep_unit():
    ch = PulseChannel(44100, channel_id=1)
    ch.set_volume(1.0)
    ch.set_decay(0.05)
    ch.set_frequency(440.0)
    first = ch.generate(512)
    later = ch.generate(3000)
    assert float(np.max(np.abs(first))) > 0.0
    # After >50ms decay, envelope has reached 0.
    assert float(np.max(np.abs(later[-256:]))) == 0.0

    # Authentic upward sweep (negate=True reduces timer -> frequency rises).
    ch2 = PulseChannel(44100, channel_id=1)
    ch2.set_volume(1.0)
    ch2.set_frequency(220.0)
    start_freq = ch2.frequency
    ch2.configure_sweep(enabled=True, period=0, negate=True, shift=4)
    ch2.generate(4410)  # 100ms
    assert ch2.frequency > start_freq * 1.5

    # Hardware quirk: Pulse 1 uses one's complement (-change - 1), Pulse 2 uses -change.
    p1 = PulseChannel(44100, channel_id=1)
    p2 = PulseChannel(44100, channel_id=2)
    p1.configure_sweep(enabled=True, period=0, negate=True, shift=3)
    p2.configure_sweep(enabled=True, period=0, negate=True, shift=3)
    assert p1.sweep.target_timer(200) == p2.sweep.target_timer(200) - 1


def test_pal_region_and_authentic_triangle():
    ntsc_freq = apu.quantize_pulse_frequency(440.0, apu.region_clock("ntsc"))
    pal_freq = apu.quantize_pulse_frequency(440.0, apu.region_clock("pal"))
    assert ntsc_freq != pal_freq
    with pytest.raises(ValueError):
        apu.region_clock("secam")

    tri = TriangleChannel(44100, authentic_volume=True)
    tri.set_volume(0.1)
    tri.set_frequency(220.0)
    # Warm past attack ramp
    tri.generate(256)
    steady = tri.generate(512)
    # Fixed hardware DAC reaches 15 regardless of volume knob.
    assert float(steady.max()) >= 14.5


def test_noise_length_counter_is_sample_accurate():
    noise = NoiseChannel(44100)
    noise.set_volume(1.0)
    noise.set_period(4)
    # 100-sample burst inside a 1024-sample block must finish releasing inside the same block.
    noise.trigger(duration=100 / 44100.0)
    out = noise.generate(1024)
    assert not noise.active
    assert float(np.max(np.abs(out[:100]))) > 0.0
    # After 100 + ~265 release samples, tail must be silent.
    assert float(np.max(np.abs(out[450:]))) == 0.0


@pytest.mark.parametrize("kind", ["noise", "dmc", "looped", "exhausted"])
@pytest.mark.parametrize("duration", [511, 512, 513])
def test_percussion_release_does_not_depend_on_block_boundary(kind, duration):
    def render(sizes):
        if kind == "noise":
            channel = NoiseChannel()
        else:
            channel = DMCChannel()
            data = np.linspace(-1, 1, duration if kind == "exhausted" else 1024, dtype=np.float32)
            channel.load_sample(data, loop=kind == "looped")
        channel.trigger(duration=None if kind == "exhausted" else duration / 44100)
        return np.concatenate([channel.generate(n) for n in sizes])

    expected = render([1024])
    assert expected[:duration].max() > 0
    assert np.allclose(render([512, 512]), expected, atol=1e-4)


def test_dmc_multi_sample_dpcm_and_no_dc_tail():
    dmc = DMCChannel(44100)
    dmc.set_volume(1.0)

    # Multi-sample bank switching
    dmc.load_sample(np.full(50, 1.0, dtype=np.float32), sample_id="hi")
    dmc.load_sample(np.full(50, -1.0, dtype=np.float32), sample_id="lo")

    dmc.trigger(sample_id="hi")
    out_hi = dmc.generate(600)
    assert float(out_hi[:50].max()) > 50.0
    # After sample ends and 6ms release (~265 samples), tail must decay to 0 (no 63.5 DC step).
    assert float(np.max(np.abs(out_hi[400:]))) == 0.0
    assert not dmc.active

    dmc.trigger(sample_id="lo")
    out_lo = dmc.generate(40)
    assert float(out_lo.max()) < 1.0

    # 1-bit DPCM decoding
    dpcm = bytes([0xFF, 0xFF, 0x00, 0x00, 0xAA, 0x55])
    dmc.load_dpcm(dpcm, sample_id="drum", rate_index=15)
    assert "drum" in dmc.sample_bank
    assert len(dmc.sample_bank["drum"]) > 0
    dmc.trigger(sample_id="drum")
    out_dpcm = dmc.generate(256)
    assert float(out_dpcm.max()) > 0.0
