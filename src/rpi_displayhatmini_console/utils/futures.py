import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar, overload

from ..logger import logger

T = TypeVar("T")


@overload
async def race(
    *awaitables: Awaitable[T],
    timeout: float,
) -> T: ...


@overload
async def race(
    *awaitables: Awaitable[T],
    timeout: None = ...,
) -> T | None: ...


async def race(*awaitables: Awaitable[T], timeout: float | None = None) -> T | None:
    """
    Wait for the first awaitable to complete and return its result.

    Parameters
    ----------
    *awaitables : asyncio.Future
        The awaitables to wait for.

    timeout : float | None, optional
        The maximum time to wait for the awaitables to complete. If None, wait indefinitely.

    Returns
    -------
    The result of the first awaitable to complete, or None if no awaitables completed within the timeout period.
    """
    done, pending = await asyncio.wait(
        [asyncio.ensure_future(a) for a in awaitables],
        return_when=asyncio.FIRST_COMPLETED,
        timeout=timeout,
    )

    if not done:
        logger.debug("No awaitables completed within the timeout period.")
        return None

    for task in pending:
        task.cancel()

    return done.pop().result()


async def timeout(
    awaitable: Awaitable[T],
    *,
    timeout: float,
    otherwise: Callable[[], T],
) -> T:
    """
    Wait for the given awaitable to complete within the specified timeout.

    Parameters
    ----------
    awaitable : asyncio.Future
        The awaitable to wait for.

    timeout : float
        The maximum time to wait for the awaitable to complete.

    Returns
    -------
    The result of the awaitable if it completes within the timeout period.
    If the awaitable does not complete within the timeout period, the result of
    the `otherwise` callable is returned.
    """
    try:
        return await asyncio.wait_for(awaitable, timeout=timeout)
    except TimeoutError:
        logger.debug("Awaitable did not complete within the timeout period.")
        return otherwise()
