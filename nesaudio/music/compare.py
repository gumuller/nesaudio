"""Objective reference checks. No recording or score leaves the machine."""

from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

from ..audio.render import render_file
from .parser import NAUParser, Song
from .tracker import TRACKS


def _events(song: Song, name: str) -> list[tuple[float, float, str, tuple]]:
    ch = song.channels.get(name)
    if not ch or not ch.enabled:
        return []
    events: list[tuple[float, float, str, tuple]] = [
        (n.time, n.duration, f"{n.frequency:.1f} Hz",
         (n.duty_cycle or ch.duty_cycle, song.instruments.get(n.instrument), n.decay,
          n.slide_frequency, n.vibrato_rate, n.vibrato_depth, n.vibrato_delay))
        for n in ch.notes if n.frequency > 0
    ]
    events.extend((hit.time, hit.duration, f"P{hit.period}", (hit.mode or ch.mode, hit.decay))
                  for hit in ch.noise_notes)
    events.extend((s.time, s.duration, s.sample_id, (song.samples.get(s.sample_id),))
                  for s in ch.dmc_samples)
    return sorted(events, key=lambda event: event[0])


def compare_scores(song: Song, reference: Song) -> str:
    rows = [
        f"Tempo: {song.tempo} vs {reference.tempo} BPM | "
        f"Duration: {song.duration:.3f} vs {reference.duration:.3f}s",
        f"Loop start (s): {song.loop_start} vs {reference.loop_start}",
    ]
    for name in TRACKS:
        notes, expected = _events(song, name), _events(reference, name)
        if not notes and not expected:
            continue
        overlaps = sum(a[0] + a[1] > b[0] + 0.001 for a, b in zip(notes, notes[1:]))
        offsets, gates = [], []
        i = j = mismatches = timbre = 0
        while i < len(notes) and j < len(expected):
            diff = notes[i][0] - expected[j][0]
            if diff < -0.05:
                i += 1
            elif diff > 0.05:
                j += 1
            else:
                offsets.append(abs(diff))
                gates.append(abs(notes[i][1] - expected[j][1]))
                mismatches += notes[i][2] != expected[j][2]
                timbre += notes[i][3] != expected[j][3]
                i += 1
                j += 1
        paired = len(offsets)
        timing = (f"median onset/gate error {1000 * np.median(offsets):.1f}/"
                  f"{1000 * np.median(gates):.1f} ms" if paired else "no paired onsets")
        rows.append(
            f"{name}: {paired} paired, {len(notes)-paired} extra, {len(expected)-paired} missing, "
            f"{mismatches} pitch/hit differences, {timbre} patch differences, {overlaps} overlaps | {timing}"
        )
    return "\n".join(rows)


def _features(audio: np.ndarray, frame: int) -> tuple[np.ndarray, np.ndarray]:
    blocks = audio[:len(audio) // frame * frame].reshape(-1, frame)
    rms = np.sqrt(np.mean(blocks ** 2, axis=1))
    if not len(rms) or not np.max(rms):
        raise ValueError("Reference comparison needs audible audio of at least 40 ms")
    # Keep a fixed number of broad spectral bands instead of the entire spectrogram.
    bands = []
    window = np.hanning(frame)
    for i in range(0, len(blocks), 256):
        spectra = np.abs(np.fft.rfft(blocks[i:i + 256] * window, axis=1))
        bands.append(np.add.reduceat(spectra, np.arange(0, spectra.shape[1], 4), axis=1))
    return rms / np.max(rms), np.vstack(bands)


def compare_files(source: Path, reference: Path) -> str:
    if reference.suffix.lower() == ".nau":
        parser = NAUParser()
        return compare_scores(parser.parse(str(source)), parser.parse(str(reference)))
    if reference.suffix.lower() != ".wav":
        raise ValueError("Reference must be .nau or .wav")
    rate, pcm = wavfile.read(reference)
    recorded = pcm.astype(np.float32)
    if pcm.dtype == np.uint8:
        recorded -= 128
    if recorded.ndim == 2:
        recorded = recorded.mean(axis=1)
    rendered = render_file(str(source), sample_rate=rate)
    frame = max(1, round(rate * 0.04))
    x, a = _features(rendered, frame)
    y, b = _features(recorded, frame)
    lags = signal.correlation_lags(len(x), len(y))
    correlation = signal.correlate(x, y, method="fft")
    lag = int(lags[np.argmax(np.where(abs(lags) <= 50, correlation, -np.inf))])
    ai, bi = max(0, lag), max(0, -lag)
    count = min(len(x) - ai, len(y) - bi)
    a, b = a[ai:ai + count], b[bi:bi + count]
    norm = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
    similarity = np.sum(a * b, axis=1) / np.maximum(norm, 1e-15)
    active = np.any(a > 1e-12, axis=1) | np.any(b > 1e-12, axis=1)
    if not np.any(active):
        raise ValueError("No audible overlap between the two files")
    return (
        f"Rendered vs reference: {len(rendered)/rate:.3f}s vs {len(recorded)/rate:.3f}s\n"
        f"Envelope offset: {1000 * lag * frame / rate:+.0f} ms | "
        f"Mean spectral similarity: {similarity[active].mean():.3f} (40 ms windows; not a note score)"
    )
