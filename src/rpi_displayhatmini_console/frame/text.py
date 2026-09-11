from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Literal, NamedTuple, overload

import rpi_displayhatmini_fonts
from PIL import ImageDraw, ImageFont, ImageText

from ..logger import logger
from . import common


class TextFont(NamedTuple):
    """
    Named tuple representing a text font.

    This named tuple defines the attributes of a text font, including its name,
    file path, and size. It can be used to specify the font to be used in display
    frames.
    """

    path_components: tuple[str, ...]
    """
    Where to find the font file, relative to the
    :class:`rpi_displayhatmini_fonts` package.
    """

    size: int
    """
    The size of the font, in points. This determines how large the text will be
    when rendered in the display frame.
    """

    colour: common.ColourPalette
    """
    The colour of the font, represented by a member of the :class:`ColourPalette`
    enum. This determines the colour of the text when rendered in the display
    frame.
    """

    @property
    def path(self) -> Path:
        """
        Get the full path to the font file.

        Returns
        -------
        Path
            The full path to the font file, constructed from the path
            components.

            Raises :class:`FileNotFoundError` if the font file is not found.
        """
        path = rpi_displayhatmini_fonts.path_to(*self.path_components, verify=True)

        if path is None:
            raise FileNotFoundError(
                f"Font file not found: {'/'.join(self.path_components)}"
            )

        return path

    @property
    def font(self) -> ImageFont.FreeTypeFont | None:
        """
        Get the PIL ImageFont object for this font.

        Returns
        -------
        ImageFont.FreeTypeFont | None
            The PIL ImageFont object for this font, created from the font file and
            size.

            If the font file is not found, returns None.
        """
        path = self.path
        if path is None:
            return None

        return ImageFont.truetype(str(path), self.size)


class FontPalette(Enum):
    """
    Enum representing a font palette for display frames.

    This enum defines a set of named fonts that can be used in display frames.
    Each font is represented by its file path.
    """

    CLOCK_DATE = TextFont(
        path_components=("SmoochSans-VariableFont_wght.ttf",),
        size=48,
        colour=common.ColourPalette.CLOCK_DATE_TEXT,
    )
    CLOCK_FACE = TextFont(
        path_components=("SmoochSans-VariableFont_wght.ttf",),
        size=96,
        colour=common.ColourPalette.CLOCK_FACE_TEXT,
    )
    TITLE = TextFont(
        path_components=("SmoochSans-VariableFont_wght.ttf",),
        size=48,
        colour=common.ColourPalette.TITLE_TEXT,
    )
    BODY = TextFont(
        path_components=("SmoochSans-VariableFont_wght.ttf",),
        size=32,
        colour=common.ColourPalette.BODY_TEXT,
    )
    BODY_TECHNICAL = TextFont(
        path_components=("IosevkaCharonMono-Light.ttf",),
        size=26,
        colour=common.ColourPalette.BODY_TEXT,
    )
    LABEL_TECHNICAL = TextFont(
        path_components=("IosevkaCharonMono-Light.ttf",),
        size=26,
        colour=common.ColourPalette.CLOCK_DATE_TEXT,
    )
    CAPTION_TECHNICAL = TextFont(
        path_components=("IosevkaCharonMono-Light.ttf",),
        size=16,
        colour=common.ColourPalette.BODY_TEXT,
    )


@overload
def draw_text(
    frame: common.DisplayFrame,
    *,
    text: str,
    pos: common.Dimensions,
    font: FontPalette,
    anchor: Literal["lt", "rt", "lb", "rb", "mm", "lm"] = ...,
    colour: common.ColourPalette | None = ...,
    draw_if: Callable[[ImageText.Text], bool],
) -> ImageText.Text | None: ...


@overload
def draw_text(
    frame: common.DisplayFrame,
    *,
    text: str,
    pos: common.Dimensions,
    font: FontPalette,
    anchor: Literal["lt", "rt", "lb", "rb", "mm", "lm"] = ...,
    colour: common.ColourPalette | None = ...,
    draw_if: None = ...,
) -> ImageText.Text: ...


def draw_text(
    frame: common.DisplayFrame,
    *,
    text: str,
    pos: common.Dimensions,
    font: FontPalette,
    # There are a lot more anchors than this:
    # https://pillow.readthedocs.io/en/stable/handbook/text-anchors.html
    # horizontal: lmrs
    # vertical: atmsbd
    anchor: Literal["lt", "rt", "lb", "rb", "mm", "lm"] = "lt",
    colour: common.ColourPalette | None = None,
    draw_if: Callable[[ImageText.Text], bool] | None = None,
) -> ImageText.Text | None:
    """
    Draw text on a display frame.

    Parameters
    ----------
    frame : DisplayFrame
        The display frame to draw the text on.
    text : str
        The text to be drawn.
    pos : Dimensions
        The position (x, y) where the text should be drawn on the frame.
    font : FontPalette
        The font to be used for rendering the text, specified as a member of the
        FontPalette enum.
    colour : ColourPalette | None, optional
        Overrides `font`'s own colour for this call only. Useful for reusing a
        font/size (e.g. a small caption) with a colour that doesn't otherwise
        warrant its own `FontPalette` entry - e.g. colour-coding a chart's
        legend to match its plotted series. Defaults to `font`'s own colour.

    Returns
    -------
    ImageText.Text
        The PIL ImageText object representing the drawn text.

    None
        If the draw_if callable is provided and returns False for the generated
        ImageText object, the text will not be drawn, and None will be returned.

    Raises
    ------
    FileNotFoundError
        If the specified font file is not found.
    """
    pil_font = font.value.font
    if pil_font is None:
        raise FileNotFoundError(
            f"Font file not found: {'/'.join(font.value.path_components)}"
        )

    pil_text = ImageText.Text(
        text=text,
        font=pil_font,
    )

    if draw_if is not None and not draw_if(pil_text):
        logger.debug(
            "Text '{text}' not drawn because draw_if returned False.", text=text[:20]
        )
        return None

    d = ImageDraw.Draw(frame)
    d.text(
        xy=common.dim_to_tuple(pos),
        text=pil_text,
        fill=(colour or font.value.colour).value,
        anchor=anchor,
    )
    return pil_text
