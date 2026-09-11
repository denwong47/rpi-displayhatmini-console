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
        pos = [frame.width // 2, frame.height // 2]  # Center of the frame
        anchor: Literal["mm"] = "mm"  # left-top anchor for text placement

        current_time = datetime.now(tz=self.tzinfo)
        show_colon = current_time.second % 2 == 0  # Blink colon every second
        time_format = "%H:%M:%S" if show_colon else "%H:%M %S"
        time_string = current_time.strftime(time_format)

        draw_text(
            frame, text=time_string, pos=pos, font=FontPalette.TITLE, anchor=anchor
        )
