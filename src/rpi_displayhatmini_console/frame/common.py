from collections.abc import Sequence
from enum import Enum
from typing import TypeAlias

from PIL import Image
from pydantic import ConfigDict, alias_generators

DisplayFrame: TypeAlias = Image.Image
"""
Type Alias for a display frame, which is represented as a PIL Image object.

In the future, this alias can be updated to accommodate different frame
representations if needed.
"""

Dimensions: TypeAlias = Sequence[int]
"""
Type Alias for the dimensions of a display frame, represented as a tuple of two
integers (width, height).
"""

DEFAULT_DIMENSIONS: Dimensions = (320, 240)
"""
Default dimensions for a display frame, set to 320 pixels in width and 240
pixels in height. This is for the Pimoroni Display HAT Mini. If you have a
different display, you may need to adjust these dimensions accordingly.
"""

FRAME_MODEL_CONFIG: ConfigDict = ConfigDict(
    arbitrary_types_allowed=True,
    alias_generator=alias_generators.to_camel,
    populate_by_name=True,
)
"""
Pydantic model configuration for display frames.
"""


class ColourPalette(Enum):
    """
    Enum representing a colour palette for display frames.

    This enum defines a set of named colours that can be used in display frames.
    Each colour is represented by its RGB value.
    """

    BACKGROUND = (0, 0, 0)  # Black
    CLOCK_DATE_TEXT = (128, 128, 255)  # Blue
    CLOCK_FACE_TEXT = (255, 255, 255)  # Gray
    TITLE_TEXT = (255, 255, 255)  # White
    BODY_TEXT = (192, 192, 192)  # Light Grey
    SUCCESS_TEXT = (0, 200, 0)  # Green
    WARNING_TEXT = (255, 255, 0)  # Yellow
    ERROR_TEXT = (255, 0, 0)  # Red
    INFO_TEXT = (0, 64, 255)  # Cyan


def dim_to_tuple(dimensions: Dimensions) -> tuple[int, int]:
    """
    Convert a Dimensions object to a tuple of two integers.

    Parameters
    ----------
    dimensions : Dimensions
        The dimensions to convert.

    Returns
    -------
    tuple[int, int]
        A tuple containing the width and height as integers.
    """
    if len(dimensions) != 2:
        raise ValueError(
            "Dimensions must be a sequence of two integers (width, height)."
        )

    return (dimensions[0], dimensions[1])


def new_frame(dimensions: Dimensions = DEFAULT_DIMENSIONS) -> DisplayFrame:
    """
    Create a new display frame with the specified dimensions.

    Args:
        dimensions (Dimensions): The dimensions of the new frame. Defaults to
            DEFAULT_DIMENSIONS.

    Returns:
        DisplayFrame: A new display frame represented as a PIL Image object.
    """
    # Remember that `Image` here is a Module, not the class!
    # For some reason the `Image` class does not have a `new` constructor.
    return Image.new("RGB", dim_to_tuple(dimensions), ColourPalette.BACKGROUND.value)
