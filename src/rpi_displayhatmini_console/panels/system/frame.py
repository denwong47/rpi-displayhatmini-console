import asyncio
import contextlib
import math
from typing import Literal, override

import numpy as np
import psutil
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PIL import Image
from pydantic import Field

from ...frame import common
from ...frame.common import DisplayFrame, dim_to_tuple
from ...frame.progress import INVERTED_TRAFFIC_LIGHT_PALETTE, ProgressBar
from ...frame.protocols import CanGenerateFrame
from ...frame.text import FontPalette, draw_text

SAMPLE_INTERVAL = 5.0
"""
Interval, in seconds, between CPU/memory usage samples.
"""

HISTORY_DURATION = 2 * 60 * 60
"""
How much history, in seconds, `history` retains - 2 hours.
"""

MAX_SAMPLES = int(HISTORY_DURATION / SAMPLE_INTERVAL)
"""
Maximum number of rows retained in `SystemFrame.history` (1440 at the
defaults above: 2 hours of 5-second samples).
"""

CHART_SIZE = (296, 108)
"""
(width, height), in pixels, of the rendered CPU/memory area chart.
"""

CHART_DPI = 100
"""
DPI used only to translate `CHART_SIZE` (pixels) into the figure size
matplotlib wants (inches); doesn't otherwise affect the rendered chart.
"""

DISK_BAR_SIZE = (120, 18)
"""
(width, height), in pixels, of the boot-drive free-space progress bar.
"""

TEMPERATURE_SCALE = (20.0, 90.0)
"""
Fixed (min, max) °C range for the temperature line's own y-axis. Fixed
(rather than auto-scaled to the recorded min/max) so the line's vertical
position is directly comparable across renders instead of rescaling - and
therefore visually shifting - every time a new extreme is recorded. 90°C is
close to the Pi's thermal-throttling point, so the line approaching the top
of the chart is a meaningful signal.
"""

LABEL_VALUE_GAP = 8
"""
Horizontal gap, in pixels, matching the same constant in `panels.network.frame`.
"""


def _format_bytes(n: float) -> str:
    """
    Format a byte count as a short human-readable string, e.g. "3.2 GB".
    """
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PB"


def _read_cpu_temperature() -> float | None:
    """
    Read the CPU temperature in Celsius via `psutil`, or None if unavailable
    (e.g. not running on Linux, or this board doesn't expose a `cpu_thermal`
    sensor).
    """
    try:
        entries = psutil.sensors_temperatures().get("cpu_thermal")
    except AttributeError:
        # `sensors_temperatures` doesn't exist on non-Linux platforms.
        return None

    if not entries:
        return None

    return entries[0].current


class SystemFrame(CanGenerateFrame):
    """
    A frame that displays CPU/memory usage history as an area chart, and the
    boot drive's free space as a progress bar.
    """

    boot_drive: str = Field(
        default="/",
        description="Path passed to `psutil.disk_usage()` for the disk-space bar.",
    )

    history: np.ndarray = Field(
        default_factory=lambda: np.empty((0, 3), dtype=np.float64),
        exclude=True,
        description=(
            "Rolling (oldest-first, up to `MAX_SAMPLES` rows) matrix of "
            "[cpu_percent, mem_percent, cpu_temperature_celsius] samples, "
            "appended to by the background task started in `context()`. "
            "`cpu_temperature_celsius` is NaN for any sample taken while "
            "`_read_cpu_temperature()` couldn't get a reading."
        ),
    )

    disk_bar: ProgressBar = Field(
        default_factory=lambda: ProgressBar(palette=INVERTED_TRAFFIC_LIGHT_PALETTE),
        exclude=True,
        description=(
            "Reusable progress bar for the boot drive's free space - high is "
            "good, hence the inverted (green at 100%) palette."
        ),
    )

    @override
    def context(self) -> contextlib.AbstractAsyncContextManager[None]:
        """
        Start a background task sampling CPU and memory usage every
        `SAMPLE_INTERVAL` seconds, for as long as this frame generator is in use.
        """

        @contextlib.asynccontextmanager
        async def _context():
            async def _monitor():
                # `psutil.cpu_percent()` reports usage since its *previous*
                # call (process-global state, not per-instance) - this first
                # call is only to establish that baseline; its return value
                # is meaningless and discarded.
                psutil.cpu_percent()
                while True:
                    await asyncio.sleep(SAMPLE_INTERVAL)
                    temperature = _read_cpu_temperature()
                    sample = [
                        psutil.cpu_percent(),
                        psutil.virtual_memory().percent,
                        temperature if temperature is not None else float("nan"),
                    ]
                    self.history = np.vstack([self.history, sample])[-MAX_SAMPLES:]

            task = asyncio.create_task(_monitor(), name="system-monitor")
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        return _context()

    async def update(self):
        """
        Update the internal state of the frame generator.

        This is typically for the purpose of updating any dynamic content that
        may be displayed in the frame.
        """
        # Sampling happens on its own schedule in the background task started
        # by `context()`, not per render cycle, so there's nothing to do here.
        pass

    def _render(self, *, frame: DisplayFrame):
        pos = [12, 12]

        pos[1] = self._draw_title(frame, pos=pos, text="System")
        pos[1] += 8

        cpu_now, mem_now, temp_now = (
            self.history[-1] if len(self.history) else (0.0, 0.0, float("nan"))
        )
        pos[1] = self._draw_legend(
            frame, pos=pos, cpu=cpu_now, mem=mem_now, temperature=temp_now
        )

        chart = self._render_chart(size=CHART_SIZE)
        frame.paste(chart, (pos[0], pos[1]))
        pos[1] += CHART_SIZE[1] + 16

        usage = psutil.disk_usage(self.boot_drive)
        self.disk_bar.progress = usage.free / usage.total
        self._draw_disk_row(frame, pos=pos, usage=usage)

    def _draw_legend(
        self,
        frame: DisplayFrame,
        *,
        pos: list[int],
        cpu: float,
        mem: float,
        temperature: float,
    ) -> int:
        """
        Draw the current CPU/memory/temperature readings, colour-matched to
        the chart's series, as a compact one-line legend.

        Returns
        -------
        int
            The y-coordinate at which the next line should be drawn.
        """
        anchor: Literal["lt"] = "lt"
        spacing = 1
        gap = 16

        temp_text = "n/a" if math.isnan(temperature) else f"{temperature:.0f}°C"
        labels = (
            (f"CPU {cpu:.0f}%", common.ColourPalette.INFO_TEXT),
            (f"Mem {mem:.0f}%", common.ColourPalette.WARNING_TEXT),
            (f"Temp {temp_text}", common.ColourPalette.ERROR_TEXT),
        )

        line_pos = list(pos)
        bottom = pos[1]
        for text, colour in labels:
            pil_text = draw_text(
                frame,
                text=text,
                pos=line_pos,
                font=FontPalette.CAPTION_TECHNICAL,
                colour=colour,
                anchor=anchor,
            )
            bottom = round(pil_text.get_bbox(dim_to_tuple(line_pos), anchor=anchor)[3])
            line_pos[0] += round(pil_text.get_length()) + gap

        return bottom + spacing

    def _render_chart(self, *, size: tuple[int, int]) -> Image.Image:
        """
        Render the CPU/memory history as a filled area chart (CPU in
        `ColourPalette.INFO_TEXT`, memory in `ColourPalette.WARNING_TEXT`),
        with the CPU temperature overlaid as a plain (unfilled) line in
        `ColourPalette.ERROR_TEXT` on its own `TEMPERATURE_SCALE`-ranged axis
        (it's in °C, not a percentage, so it can't share the 0-100 axis).
        No axes/ticks/labels anywhere - just the plot area, sized to fit
        directly onto the display frame.
        """
        width_px, height_px = size

        figure = Figure(
            figsize=(width_px / CHART_DPI, height_px / CHART_DPI), dpi=CHART_DPI
        )
        canvas = FigureCanvasAgg(figure)
        ax = figure.add_axes((0.0, 0.0, 1.0, 1.0))
        ax.set_axis_off()
        ax.set_ylim(0, 100)

        background = tuple(c / 255 for c in common.ColourPalette.BACKGROUND.value)
        figure.patch.set_facecolor(background)
        ax.set_facecolor(background)

        if len(self.history) > 1:
            x = np.arange(len(self.history))
            cpu_colour = tuple(c / 255 for c in common.ColourPalette.INFO_TEXT.value)
            mem_colour = tuple(c / 255 for c in common.ColourPalette.WARNING_TEXT.value)
            temp_colour = tuple(c / 255 for c in common.ColourPalette.ERROR_TEXT.value)

            ax.set_xlim(0, len(self.history) - 1)
            for column, colour in ((0, cpu_colour), (1, mem_colour)):
                series = self.history[:, column]
                ax.fill_between(x, 0, series, color=colour, alpha=0.4, linewidth=0)
                ax.plot(x, series, color=colour, linewidth=1)

            # NaN samples (temperature unavailable at that tick) just leave a
            # gap in the line - matplotlib skips them rather than erroring.
            temp_ax = ax.twinx()
            temp_ax.set_axis_off()
            temp_ax.set_xlim(0, len(self.history) - 1)
            temp_ax.set_ylim(*TEMPERATURE_SCALE)
            temp_ax.plot(x, self.history[:, 2], color=temp_colour, linewidth=1)

        canvas.draw()
        buffer = canvas.buffer_rgba()
        image = Image.frombuffer(
            "RGBA", (width_px, height_px), buffer, "raw", "RGBA", 0, 1
        )
        return image.convert("RGB")

    def _draw_disk_row(self, frame: DisplayFrame, *, pos: list[int], usage) -> None:
        """
        Draw the "Disk" label, the free-space progress bar, and the actual
        free space (e.g. "182.3 GB free") trailing it in small caption text.
        """
        anchor: Literal["lt"] = "lt"
        bar_width, bar_height = DISK_BAR_SIZE

        label_text = draw_text(
            frame, text="Disk", pos=pos, font=FontPalette.LABEL_TECHNICAL, anchor=anchor
        )
        bar_pos = [pos[0] + round(label_text.get_length()) + LABEL_VALUE_GAP, pos[1]]

        self.disk_bar.render(frame, pos=bar_pos, size=DISK_BAR_SIZE)

        draw_text(
            frame,
            text=f"{_format_bytes(usage.free)} free",
            pos=[
                bar_pos[0] + bar_width + LABEL_VALUE_GAP,
                bar_pos[1] + bar_height // 2,
            ],
            font=FontPalette.CAPTION_TECHNICAL,
            anchor="lm",
        )

    @staticmethod
    def _draw_title(frame: DisplayFrame, *, pos: list[int], text: str) -> int:
        """
        Draw a section title at the given position.

        Returns
        -------
        int
            The y-coordinate at which the next line should be drawn.
        """
        anchor: Literal["lt"] = "lt"
        spacing = 1

        pil_text = draw_text(
            frame, text=text, pos=pos, font=FontPalette.TITLE, anchor=anchor
        )
        return round(pil_text.get_bbox(dim_to_tuple(pos), anchor=anchor)[3]) + spacing
