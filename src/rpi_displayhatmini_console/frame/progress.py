from PIL import ImageDraw
from pydantic import BaseModel, ConfigDict, Field, alias_generators, model_validator

from . import common
from .common import Dimensions, DisplayFrame, dim_to_tuple

RGB = tuple[int, int, int]

PROGRESS_MODEL_CONFIG: ConfigDict = ConfigDict(
    arbitrary_types_allowed=True,
    alias_generator=alias_generators.to_camel,
    populate_by_name=True,
    validate_assignment=True,
)
"""
Pydantic model configuration for progress bar models.

Unlike `common.FRAME_MODEL_CONFIG`, this enables `validate_assignment` so
that mutating `ProgressBar.progress` directly (the whole point of this
component - see `ProgressBar`) is still bounds-checked.
"""


class ProgressPalette(BaseModel):
    """
    A three-colour "traffic light" palette for a `ProgressBar`, plus an
    optional outline colour.

    `low`/`mid`/`high` are purely positional - which end of the bar means
    "good" is up to the caller. A ping latency bar might use `low=green,
    high=red` (low latency is good); a battery bar might reverse that.
    """

    model_config = PROGRESS_MODEL_CONFIG

    low: RGB
    mid: RGB
    high: RGB
    outline: RGB | None = None


TRAFFIC_LIGHT_PALETTE = ProgressPalette(
    low=common.ColourPalette.SUCCESS_TEXT.value,
    mid=common.ColourPalette.WARNING_TEXT.value,
    high=common.ColourPalette.ERROR_TEXT.value,
    outline=common.ColourPalette.BODY_TEXT.value,
)
"""
The default traffic-light palette: green at 0%, yellow around the midpoint,
red at 100%. Use this where a low value is "good" (e.g. latency); construct
a `ProgressPalette` with `low`/`high` swapped where a high value is "good".
"""

INVERTED_TRAFFIC_LIGHT_PALETTE = ProgressPalette(
    low=common.ColourPalette.ERROR_TEXT.value,
    mid=common.ColourPalette.WARNING_TEXT.value,
    high=common.ColourPalette.SUCCESS_TEXT.value,
)
"""
The reverse of `TRAFFIC_LIGHT_PALETTE`: red at 0%, yellow around the
midpoint, green at 100%. Use this where a high value is "good" - e.g. free
disk space, battery, signal strength.
"""


class ProgressBar(BaseModel):
    """
    A rectangular progress bar, rendered onto a `DisplayFrame` on demand.

    Mutate `progress` directly between `render()` calls instead of
    recreating the instance every frame - it's a plain, validated (bounded
    to [0, 1]) attribute, not something that needs a setter method.
    """

    model_config = PROGRESS_MODEL_CONFIG

    palette: ProgressPalette = Field(default_factory=lambda: TRAFFIC_LIGHT_PALETTE)
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    low_threshold: float = Field(
        default=1 / 3,
        ge=0.0,
        le=1.0,
        description="Progress below this is binned into `palette.low`.",
    )
    high_threshold: float = Field(
        default=2 / 3,
        ge=0.0,
        le=1.0,
        description="Progress at or above this is binned into `palette.high`.",
    )

    @model_validator(mode="after")
    def _check_thresholds(self):
        if self.low_threshold > self.high_threshold:
            raise ValueError("low_threshold must not be greater than high_threshold.")
        return self

    @property
    def colour(self) -> RGB:
        """
        The fill colour for the current `progress`, binned per the traffic
        light thresholds.
        """
        if self.progress < self.low_threshold:
            return self.palette.low
        if self.progress < self.high_threshold:
            return self.palette.mid
        return self.palette.high

    def render(self, frame: DisplayFrame, *, pos: Dimensions, size: Dimensions) -> None:
        """
        Draw this progress bar onto `frame`.

        Parameters
        ----------
        frame : DisplayFrame
            The display frame to draw onto.
        pos : Dimensions
            The (x, y) position of the bar's top-left corner.
        size : Dimensions
            The (width, height) of the bar.
        """
        x, y = dim_to_tuple(pos)
        w, h = dim_to_tuple(size)

        draw = ImageDraw.Draw(frame)

        fill_width = round(w * self.progress)
        if fill_width > 0:
            draw.rectangle((x, y, x + fill_width - 1, y + h - 1), fill=self.colour)

        if self.palette.outline is not None:
            draw.rectangle((x, y, x + w - 1, y + h - 1), outline=self.palette.outline)
