from datetime import datetime, timezone
from typing import Literal

from pydantic import Field

from ...frame.common import DisplayFrame
from ...frame.protocols import CanGenerateFrame
from ...frame.text import FontPalette, draw_text


class ClockFrame(CanGenerateFrame):
    """
    A frame that displays the current time.
    """

    tzinfo: timezone = Field(
        default_factory=lambda: timezone.utc,
        description="Timezone for displaying the current time.",
    )

    async def update(self):
        """
        Update the internal state of the frame generator.

        This is typically for the purpose of updating any dynamic content that
        may be displayed in the frame.
        """
        # For this frame, we don't have any dynamic content to update, so we can
        # simply pass here. However, this method is provided for consistency with
        # other frame generators that may have dynamic content.
        pass

    def _render(self, *, frame: DisplayFrame):
        spacing = -16
        pos = [frame.width // 2, frame.height // 2]  # Center of the frame
        anchor: Literal["mm"] = "mm"  # middle-middle anchor for text placement

        current_time = datetime.now(tz=self.tzinfo)
        show_colon = current_time.second % 2 == 0  # Blink colon every second
        time_format = "%H:%M" if show_colon else "%H %M"
        time_string = current_time.strftime(time_format)

        draw_text(
            frame,
            text=time_string,
            pos=[pos[0], pos[1] - (FontPalette.CLOCK_DATE.value.size + spacing) // 2],
            font=FontPalette.CLOCK_FACE,
            anchor=anchor,
        )

        draw_text(
            frame,
            text=current_time.strftime("%a %d %b"),
            pos=[pos[0], pos[1] + (FontPalette.CLOCK_FACE.value.size + spacing) // 2],
            font=FontPalette.CLOCK_DATE,
            anchor=anchor,
        )
