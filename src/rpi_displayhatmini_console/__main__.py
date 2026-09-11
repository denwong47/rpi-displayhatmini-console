import asyncio
import contextlib
import time as timer

from .device import pimoroni_displayhatmini
from .device.protocol import CanDisplayFrame
from .frame.protocols import CanGenerateFrame, CompositeFrame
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

        async with contextlib.AsyncExitStack() as stack:
            # Enter each frame's context so any background tasks/resources it
            # owns (e.g. a periodic connectivity probe) start before we begin
            # displaying, and are cleanly stopped on shutdown.
            for frame_generator in [*static_frames, *dynamic_frames.values()]:
                await stack.enter_async_context(frame_generator.context())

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
