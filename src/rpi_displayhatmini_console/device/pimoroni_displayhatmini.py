"""
Pimoroni Display HAT Mini device implementation.

FIXME This module currently does not play well with any other device sharing the
GPIO pins, as it sets up the GPIO mode and pin configurations. If you want to
use this device alongside others, consider refactoring the GPIO setup to be at
global scope with a manager of sorts.
"""

import asyncio
import contextlib
from collections.abc import Callable, Coroutine
from enum import IntEnum
from typing import AsyncContextManager, Self

import RPi.GPIO as GPIO
from pydantic import Field, model_validator
from ST7789 import ST7789

from ..frame.common import DisplayFrame
from ..logger import logger
from ..panels.types import PanelType
from .protocol import CanDisplayFrame


class Pin(IntEnum):
    """
    The Pinout specific to Pimoroni Display HAT Mini. This enum defines the GPIO
    pin numbers for the buttons, LEDs, and other components on the board.
    """

    BUTTON_A = 5
    BUTTON_B = 6
    BUTTON_X = 16
    BUTTON_Y = 24

    LED_R = 17
    LED_G = 27
    LED_B = 22

    SPI_PORT = 0
    SPI_CS = 1
    SPI_DC = 9
    BACKLIGHT = 13


BUTTON_TO_PANEL_MAPPING: dict[Pin, PanelType] = {
    Pin.BUTTON_A: PanelType.CLOCK,
    Pin.BUTTON_B: PanelType.NETWORK,
}
"""
A mapping of which button corresponds to which panel type. This allows for easy navigation
between different panels on the Pimoroni Display HAT Mini using the physical buttons.
"""

DIMENSIONS = (320, 240)


def map_field_to_pwm_pin(
    pin: Pin,
    frequency: int,
):
    return Field(
        default_factory=lambda: GPIO.setup(pin, GPIO.OUT) or GPIO.PWM(pin, frequency),
        exclude=True,
    )


class Device(CanDisplayFrame):
    """
    Pimoroni Display HAT Mini device implementation.
    """

    dimensions: tuple[int, int] = DIMENSIONS

    led_r_pwm: GPIO.PWM = map_field_to_pwm_pin(Pin.LED_R, 2000)
    led_g_pwm: GPIO.PWM = map_field_to_pwm_pin(Pin.LED_G, 2000)
    led_b_pwm: GPIO.PWM = map_field_to_pwm_pin(Pin.LED_B, 2000)

    backlight_pwm: GPIO.PWM = map_field_to_pwm_pin(Pin.BACKLIGHT, 500)

    st7789: ST7789 | None = Field(default=None, exclude=True)

    @classmethod
    def context(cls) -> AsyncContextManager[None]:
        """
        Context manager for the device.

        This allows for setup and teardown of resources associated with the
        device, such as GPIO pin configurations. It is intended to be used as an
        asynchronous context manager.

        This has to be called prior to instantiating the device, as it sets up
        the GPIO mode and pin configurations.

        FIXME This context manager currently does not play well with any other
        device sharing the GPIO pins, as it sets up the GPIO mode and pin
        configurations.  If you want to use this device alongside others,
        consider refactoring the GPIO setup to be at global scope with a manager
        of sorts.
        """

        @contextlib.asynccontextmanager
        async def _setup_context():
            logger.info(
                "Setting up GPIO resources for Pimoroni Display HAT Mini device."
            )
            GPIO.setwarnings(False)
            GPIO.setmode(GPIO.BCM)
            try:
                logger.info(
                    "Finished setting up GPIO resources for Pimoroni Display HAT Mini device."
                )
                yield
            finally:
                logger.info(
                    "Cleaning up GPIO resources for Pimoroni Display HAT Mini device."
                )
                GPIO.cleanup()

        return _setup_context()

    @model_validator(mode="after")
    def initialize(self) -> Self:
        """
        Initialize the device.
        """
        # Setup user buttons
        GPIO.setup(Pin.BUTTON_A, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        GPIO.setup(Pin.BUTTON_B, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        GPIO.setup(Pin.BUTTON_X, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        GPIO.setup(Pin.BUTTON_Y, GPIO.IN, pull_up_down=GPIO.PUD_UP)

        self.led_r_pwm.start(100)
        self.led_g_pwm.start(100)
        self.led_b_pwm.start(100)

        GPIO.setup(Pin.BACKLIGHT, GPIO.OUT)
        self.backlight_pwm.start(100)
        self.set_backlight(1.0)

        self.st7789 = ST7789(
            port=Pin.SPI_PORT,
            cs=Pin.SPI_CS,
            dc=Pin.SPI_DC,
            backlight=None,
            width=self.dimensions[0],
            height=self.dimensions[1],
            rotation=180,
            spi_speed_hz=60 * 1000 * 1000,
        )

        return self

    def set_led(self, r=0, g=0, b=0):
        if r < 0.0 or r > 1.0:
            raise ValueError("r must be in the range 0.0 to 1.0")
        elif g < 0.0 or g > 1.0:
            raise ValueError("g must be in the range 0.0 to 1.0")
        elif b < 0.0 or b > 1.0:
            raise ValueError("b must be in the range 0.0 to 1.0")
        else:
            self.led_r_pwm.ChangeDutyCycle((1.0 - r) * 100)
            self.led_g_pwm.ChangeDutyCycle((1.0 - g) * 100)
            self.led_b_pwm.ChangeDutyCycle((1.0 - b) * 100)

    def set_backlight(self, value: float):
        """
        Set the backlight brightness.

        Parameters
        ----------
        value : float
            The brightness value, which must be in the range 0.0 to 1.0.
        """
        if value < 0.0 or value > 1.0:
            raise ValueError("value must be in the range 0.0 to 1.0")
        self.backlight_pwm.ChangeDutyCycle(value * 100)

    async def on_button_pressed(
        self,
        *,
        pin: Pin,
        callback: Callable[[Self, int], Coroutine],
        bouncetime: int = -666,
    ):
        if pin not in (Pin.BUTTON_A, Pin.BUTTON_B, Pin.BUTTON_X, Pin.BUTTON_Y):
            raise ValueError(
                f"Invalid button pin: {pin}. Must be one of BUTTON_A, BUTTON_B, BUTTON_X, BUTTON_Y."
            )

        def button_callback(channel):
            logger.info(
                "{button} press detected on pin {pin}",
                button=pin.name,
                pin=channel,
            )
            asyncio.create_task(
                callback(self, channel),
                name=f"button-{pin.name.lower().replace('_', '-')}-callback",
            )

        GPIO.add_event_detect(
            pin, GPIO.BOTH, callback=button_callback, bouncetime=bouncetime
        )
        logger.debug(
            "Registered button press callback '{name}' for {button} on pin {pin} with bouncetime {bouncetime} ms",
            name=callback.__name__,
            button=pin.name,
            pin=pin.value,
            bouncetime=bouncetime,
        )

    def read_button(self, pin: Pin) -> bool:
        return not GPIO.input(pin.value)

    def _display_frame(self, frame: DisplayFrame):
        if self.st7789 is None:
            raise RuntimeError("ST7789 display is not initialized.")

        self.st7789.display(frame)
