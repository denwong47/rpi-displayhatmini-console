import asyncio
import contextlib
import time as timer

from .device import pimoroni_displayhatmini
from .device.pimoroni_displayhatmini import BUTTON_TO_PANEL_MAPPING, Pin
from .device.protocol import CanDisplayFrame
from .frame.protocols import CanGenerateFrame, CompositeFrame
from .logger import logger
from .panels.types import PanelType

DeviceClass: type[CanDisplayFrame] = pimoroni_displayhatmini.Device


async def display_manager():
    async with DeviceClass.context():
        update_interval = 1.0  # Update every second
        device = pimoroni_displayhatmini.Device()
        # Currently nothing, but we can add button keys etc. to the display manager in the future if needed.
        static_frames: list[CanGenerateFrame] = []
        dynamic_frames: dict[PanelType, CanGenerateFrame] = (
            PanelType.instantiate_mapping()
        )
        if not dynamic_frames:
            raise RuntimeError(
                "No dynamic frames were instantiated. Check your configuration."
            )

        panel = CompositeFrame(
            name="displayhat-mini-panel",
            members=[*static_frames, dynamic_frames[PanelType.DEFAULT]],
        )

        def switch_panel(active_device: pimoroni_displayhatmini.Device, channel: int):
            """
            Swap the active dynamic panel in `panel.members` for the one
            mapped to whichever button was pressed.

            `on_button_pressed` fires on both press and release (`GPIO.BOTH`),
            so `read_button` is checked here to ignore the release edge.
            """
            pin = Pin(channel)
            if not active_device.read_button(pin):
                return  # Released, not pressed; ignore.

            panel_type = BUTTON_TO_PANEL_MAPPING.get(pin)
            if panel_type is None:
                return  # This button isn't mapped to a panel.

            logger.info("Switching to the {panel} panel.", panel=panel_type.name)
            panel.members = [*static_frames, dynamic_frames[panel_type]]

        async with contextlib.AsyncExitStack() as stack:
            # Enter each frame's context so any background tasks/resources it
            # owns (e.g. a periodic connectivity probe) start before we begin
            # displaying, and are cleanly stopped on shutdown. Every dynamic
            # frame's context is entered up front, regardless of which one is
            # currently active, so background state (e.g. ping history) stays
            # warm across panel switches instead of restarting from scratch.
            for frame_generator in [*static_frames, *dynamic_frames.values()]:
                await stack.enter_async_context(frame_generator.context())

            for pin in BUTTON_TO_PANEL_MAPPING:
                await device.on_button_pressed(pin=pin, callback=switch_panel)

            while True:
                timestamp = timer.perf_counter()

                await device.display(frame_generator=panel)
                await asyncio.sleep(
                    max(0, timestamp + update_interval - timer.perf_counter())
                )  # Adjust the sleep duration as needed


def main():
    """
    Main entry point for the application.
    """

    asyncio.run(display_manager())


if __name__ == "__main__":
    main()
