"""
Real-time spectrum analyzer using FFT
"""

import numpy as np
from numpy.typing import NDArray
from scipy import signal
from ..config import SPECTRUM_FFT_SIZE, SPECTRUM_BINS, SAMPLE_RATE


class SpectrumAnalyzer:
    """Real-time FFT-based spectrum analyzer"""

    def __init__(self, sample_rate: int = SAMPLE_RATE, fft_size: int = SPECTRUM_FFT_SIZE):
        self.sample_rate = sample_rate
        self.fft_size = fft_size
        self._rfft_size = fft_size // 2 + 1
        self.buffer = np.zeros(fft_size, dtype=np.float32)
        self.spectrum: NDArray[np.float32] = np.zeros(self._rfft_size, dtype=np.float32)
        self.smoothed_spectrum = np.zeros(self._rfft_size, dtype=np.float32)
        self.smoothing_factor = 0.7  # Smoothing for visual appeal

        # Precompute static FFT tables so the real-time audio callback avoids allocations.
        self._window = signal.windows.hann(fft_size).astype(np.float32)
        self._freqs = np.fft.rfftfreq(fft_size, 1.0 / sample_rate)
        self._bin_edges_cache: dict[int, list[tuple[int, int]]] = {}

    def _get_bin_ranges(self, num_bins: int) -> list[tuple[int, int]]:
        """Return monotonically increasing, non-empty [start, end) rfft bin slices."""
        cached = self._bin_edges_cache.get(num_bins)
        if cached is not None:
            return cached

        max_bin = self._rfft_size
        if num_bins <= 0 or max_bin <= 1:
            return []

        raw = np.logspace(0, np.log10(max_bin), num_bins + 1)
        edges = [1]
        for i in range(1, num_bins):
            # Reserve at least 1 FFT bin for each remaining visual bin when possible.
            remaining = num_bins - i
            lower = edges[-1] + 1
            upper = max(lower, max_bin - remaining)
            val = int(round(raw[i]))
            edges.append(int(np.clip(val, lower, upper)))
        edges.append(max_bin)

        ranges: list[tuple[int, int]] = []
        for i in range(num_bins):
            start = min(edges[i], max_bin - 1)
            end = min(max(edges[i + 1], start + 1), max_bin)
            ranges.append((start, end))

        self._bin_edges_cache[num_bins] = ranges
        return ranges

    def update(self, audio_data: np.ndarray):
        """
        Update spectrum with new audio data.

        Args:
            audio_data: New audio samples
        """
        n = len(audio_data)
        if n == 0:
            return

        # Shift buffer in-place to avoid per-callback array allocation.
        if n >= self.fft_size:
            self.buffer[:] = audio_data[-self.fft_size:]
        else:
            self.buffer[:-n] = self.buffer[n:]
            self.buffer[-n:] = audio_data

        # Apply precomputed window and compute magnitude spectrum.
        windowed = self.buffer * self._window
        self.spectrum = np.abs(np.fft.rfft(windowed)).astype(np.float32)

        # Smooth for better visualization
        self.smoothed_spectrum = (
            self.smoothing_factor * self.smoothed_spectrum +
            (1.0 - self.smoothing_factor) * self.spectrum
        )

    def get_spectrum(self, num_bins: int = SPECTRUM_BINS, use_smoothed: bool = True) -> np.ndarray:
        """
        Get spectrum data binned into specified number of bins.

        Args:
            num_bins: Number of frequency bins for output
            use_smoothed: Use smoothed spectrum for visualization

        Returns:
            Array of spectrum magnitudes (num_bins,) in [0.0, 1.0]
        """
        spectrum_data = self.smoothed_spectrum if use_smoothed else self.spectrum
        ranges = self._get_bin_ranges(num_bins)
        binned: NDArray[np.float32] = np.zeros(num_bins, dtype=np.float32)

        for i, (start, end) in enumerate(ranges):
            binned[i] = float(np.max(spectrum_data[start:end]))

        # Fixed reference level so quiet signals don't appear at full scale.
        ref_level = self.fft_size / 4.0
        binned = binned / ref_level

        # 60 dB dynamic range mapped to [0, 1]
        binned = np.log10(np.maximum(binned, 1e-6))
        binned = np.clip((binned + 3.0) / 3.0, 0.0, 1.0)

        return binned.astype(np.float32)

    def get_frequency_bins(self, num_bins: int = SPECTRUM_BINS) -> np.ndarray:
        """
        Get the center frequencies for each bin.

        Args:
            num_bins: Number of bins

        Returns:
            Array of center frequencies in Hz
        """
        ranges = self._get_bin_ranges(num_bins)
        center_freqs = np.zeros(num_bins, dtype=np.float64)
        for i, (start, end) in enumerate(ranges):
            center_freqs[i] = 0.5 * (self._freqs[start] + self._freqs[end - 1])

        return center_freqs

    def get_peak_frequency(self) -> float:
        """
        Get the dominant frequency in the spectrum.

        Returns:
            Peak frequency in Hz
        """
        peak_bin = int(np.argmax(self.smoothed_spectrum))
        return float(self._freqs[peak_bin])

    def reset(self):
        """Reset the analyzer state"""
        self.buffer.fill(0)
        self.spectrum.fill(0)
        self.smoothed_spectrum.fill(0)
