import asyncio
import time as timer

from .device import pimoroni_displayhatmini
from .device.protocol import CanDisplayFrame
from .frame.protocols import CanGenerateFrame, CompositeFrame
from .panels.clock.frame import ClockFrame
from .panels.network.frame import NetworkFrame

DeviceClass: type[CanDisplayFrame] = pimoroni_displayhatmini.Device


async def display_manager():
    async with DeviceClass.context():
        update_interval = 1.0  # Update every second
        device = pimoroni_displayhatmini.Device()
        frames: list[CanGenerateFrame] = [
            ClockFrame(name="clock"),
            NetworkFrame(name="network-status"),
        ]
        panel = CompositeFrame(name="displayhat-mini-panel", members=frames)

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
