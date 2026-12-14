"""
Real-time Unicode Braille oscilloscope widget (2x4 sub-pixel dots per cell).
"""

import numpy as np
from rich.text import Text
from textual.widget import Widget

# Braille dot bit offsets indexed by [row 0..3][col 0..1].
_BRAILLE_BITS = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)


class OscilloscopeWidget(Widget):
    """High-resolution Braille waveform oscilloscope for live NES audio."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.waveform = np.zeros(256, dtype=np.float32)
        self.crt = False
        self.wave_style = "bright_cyan bold"
        self.axis_style = "grey35"

    def set_theme_styles(self, wave_style: str, axis_style: str) -> None:
        self.wave_style = wave_style
        self.axis_style = axis_style
        self.refresh()

    def update_waveform(self, samples: np.ndarray) -> None:
        self.waveform = samples
        self.refresh()

    def render(self) -> Text:
        width = max(4, self.size.width)
        height = max(2, self.size.height - 1)  # reserve 1 footer line

        px_w = width * 2
        px_h = height * 4
        mid_y = (px_h - 1) // 2

        grid = [[0 for _ in range(width)] for _ in range(height)]

        samples = self.waveform
        n = len(samples)
        if n >= 2:
            # Resample waveform cleanly onto horizontal sub-pixel columns.
            xs = np.linspace(0, n - 1, px_w)
            ys_val = np.interp(xs, np.arange(n), samples)
            peak = float(np.max(np.abs(ys_val)))
            # Gentle auto-gain on quiet signals while preserving relative shape.
            scale = 1.0 / max(peak, 0.25)
            ys_norm = np.clip(ys_val * scale * 0.9, -1.0, 1.0)
            py = np.clip(np.round((1.0 - ys_norm) * 0.5 * (px_h - 1)).astype(np.int64), 0, px_h - 1)

            prev_y = int(py[0])
            for x in range(px_w):
                cur_y = int(py[x])
                y0, y1 = (prev_y, cur_y) if prev_y <= cur_y else (cur_y, prev_y)
                cell_x = x // 2
                sub_x = x % 2
                for y in range(y0, y1 + 1):
                    grid[y // 4][cell_x] |= _BRAILLE_BITS[y % 4][sub_x]
                prev_y = cur_y
        else:
            peak = 0.0

        axis_row = mid_y // 4
        axis_bit = _BRAILLE_BITS[mid_y % 4][0] | _BRAILLE_BITS[mid_y % 4][1]

        text = Text()
        for r in range(height):
            for c in range(width):
                bits = grid[r][c]
                if bits:
                    style = self.wave_style + (" dim" if self.crt and r % 2 else "")
                    text.append(chr(0x2800 | bits), style=style)
                elif r == axis_row:
                    text.append(chr(0x2800 | axis_bit), style=self.axis_style)
                else:
                    text.append(" ")
            text.append("\n")

        footer = f"OSCILLOSCOPE  |  Peak: {peak:.2f}  |  Trigger: Rising 0V  |  {px_w}x{px_h}px"
        text.append(footer[:width], style="dim")
        return text
