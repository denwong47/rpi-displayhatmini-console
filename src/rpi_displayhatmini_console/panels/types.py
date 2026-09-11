from enum import Enum
from typing import Self

from ..frame.protocols import CanGenerateFrame
from .clock.frame import ClockFrame
from .network.frame import NetworkFrame
from .system.frame import SystemFrame


class PanelType(Enum):
    """
    Enum representing the different types of panels available in the console.
    """

    CLOCK = ClockFrame
    NETWORK = NetworkFrame
    SYSTEM = SystemFrame

    DEFAULT = CLOCK

    @classmethod
    def instantiate_mapping(
        cls,
    ) -> dict[Self, CanGenerateFrame]:
        """
        Create a mapping of panel types to their corresponding frame generator classes.

        Returns
        -------
        dict[Self, CanGenerateFrame]
            A dictionary mapping each panel type to its corresponding frame generator instance.
        """
        return {
            panel_type: panel_type.value(name=panel_type.name.lower())
            for panel_type in cls
        }
