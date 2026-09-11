from ipaddress import IPv4Address, IPv6Address
from typing import Literal

from pydantic import Field

from ... import config, logger, utils
from ...frame.common import DisplayFrame, dim_to_tuple
from ...frame.protocols import CanGenerateFrame
from ...frame.text import FontPalette, draw_text


class NetworkFrame(CanGenerateFrame):
    """
    A frame that displays the IP addresses of the specified network interfaces.
    """

    interfaces: list[str] = Field(
        default_factory=lambda: config.NET_INTERFACES,
        description="List of network interfaces to display IP addresses for.",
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
        pos = [0, 0]
        anchor: Literal["lt"] = "lt"  # left-top anchor for text placement
        spacing = 1

        for interface, ip_address in self.ip_addresses.items():
            if ip_address is not None:
                text = f"{interface}: {ip_address}"
            else:
                text = f"{interface}: No IP address"

            pil_text = draw_text(
                frame,
                text=text,
                pos=pos,
                font=FontPalette.BODY_TECHNICAL,
                anchor=anchor,
            )
            pos[1] = (
                round(pil_text.get_bbox(dim_to_tuple(pos), anchor=anchor)[3]) + spacing
            )

            if pos[1] >= frame.height:
                logger.warning(
                    "Exceeded frame height while rendering network interfaces. Stopping rendering."
                )
                break  # Stop rendering if we exceed the frame height

    @property
    def ip_addresses(self) -> dict[str, IPv4Address | IPv6Address | None]:
        """
        Get the IP addresses for the specified network interfaces.

        Returns
        -------
        dict[str, IPv4Address | IPv6Address | None]
            A dictionary mapping each interface name to its corresponding IP address.
            If an interface does not have an IP address, it will be mapped to None.
        """
        return utils.interfaces.get_ip_addresses(self.interfaces)
