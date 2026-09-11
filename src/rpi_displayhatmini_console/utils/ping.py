from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Self, cast

from asyncping3 import ping
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    IPvAnyAddress,
    alias_generators,
    computed_field,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from ..logger import logger
from .futures import wait_at_least

PING_MODEL_CONFIG: ConfigDict = ConfigDict(
    alias_generator=alias_generators.to_camel,
    populate_by_name=True,
)
"""
Pydantic model configuration for ping-related models.
"""

DEFAULT_TIMEOUT = 15
"""
The default timeout for a single ping request, in seconds.
"""

DEFAULT_MIN_INTERVAL = 2
"""
The default minimum interval between consecutive ping requests in seconds.
"""

DEFAULT_HISTORY = 10
"""
The default maximum length of a :class:`PingResponse` chain of previous results.
"""


class PingStatus(StrEnum):
    """
    Connectivity status inferred from a chain of ping responses.
    """

    HEALTHY = "ok"
    UNSTABLE = "unstable"
    OFFLINE = "offline"


class PingHistorySummary(BaseModel):
    """
    Summary of a :class:`PingResponse` chain of previous results.
    """

    model_config = PING_MODEL_CONFIG

    total: int = Field(..., description="Total number of ping attempts.")
    successful: int = Field(..., description="Number of successful ping attempts.")
    success_rate: float = Field(
        ..., description="Success rate of ping attempts as a float between 0 and 1."
    )
    mean_rtt: float | None = Field(
        default=None, description="Mean round-trip time (RTT) of successful pings."
    )
    max_rtt: float | None = Field(
        default=None, description="Maximum round-trip time (RTT) of successful pings."
    )


class PingResponse(BaseModel):
    """
    The result of a single ping attempt, optionally chained to the result that
    preceded it so that a rolling status/summary can be derived without a
    separate history buffer.
    """

    model_config = PING_MODEL_CONFIG

    previous_result: Annotated["PingResponse | None", SkipJsonSchema] = Field(
        default=None,
        exclude=True,
        description="A reference to the previous ping response, if any.",
    )

    host: IPvAnyAddress = Field(..., description="The IP address of the host.")
    status: PingStatus = Field(
        default=PingStatus.OFFLINE, description="The connectivity status of the host."
    )
    rtt: float | None = Field(..., description="The round-trip time in seconds.")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(tz=UTC),
        description="The timestamp of the ping response in UTC.",
    )

    @classmethod
    def empty(cls, host: IPvAnyAddress) -> Self:
        """
        Create an empty (never-pinged) `PingResponse` for the given host.
        """
        return cls(host=host, status=PingStatus.OFFLINE, rtt=None)

    @model_validator(mode="after")
    def _infer_status(self) -> Self:
        """
        Infer the connectivity status from the recent success rate.
        """
        match self.success_rate():
            case rate if rate >= 0.95:
                self.status = PingStatus.HEALTHY
            case rate if rate > 0:
                self.status = PingStatus.UNSTABLE
            case _:
                self.status = PingStatus.OFFLINE
        return self

    @computed_field
    @property
    def summary(self) -> PingHistorySummary:
        """
        Summarize this response and the chain of results that preceded it.
        """
        total = 0
        successful = 0
        rtts = []
        current: PingResponse | None = self

        while current is not None:
            total += 1
            if current.rtt is not None:
                successful += 1
                rtts.append(current.rtt)
            current = current.previous_result

        mean_rtt = sum(rtts) / len(rtts) if rtts else None
        max_rtt = max(rtts) if rtts else None

        return PingHistorySummary(
            total=total,
            successful=successful,
            success_rate=successful / total if total > 0 else 0.0,
            mean_rtt=mean_rtt,
            max_rtt=max_rtt,
        )

    def prune_chain(self, *, max_length: int = DEFAULT_HISTORY) -> None:
        """
        Truncate the chain of previous results to at most `max_length` entries
        (including this one), so the chain doesn't grow without bound.
        """
        if max_length <= 1:
            self.previous_result = None
            return

        current = self
        count = 1
        while current.previous_result is not None and count < max_length:
            count += 1
            current = current.previous_result

        if current.previous_result is not None:
            current.previous_result = None

    def success_rate(
        self, *, up_to: int | None = None, max_rtt: float | None = None
    ) -> float:
        """
        Calculate the success rate over this result and the chain of results
        that preceded it.

        Parameters
        ----------
        up_to : int | None, optional
            The maximum number of results (including this one) to consider.
            If None, the entire chain is considered.
        max_rtt : float | None, optional
            If given, a successful ping with an RTT above this value is
            counted as unsuccessful.
        """
        success_count = 0
        total_count = 0
        current: PingResponse | None = self

        while current is not None and (up_to is None or total_count < up_to):
            if current.rtt is not None and (max_rtt is None or current.rtt <= max_rtt):
                success_count += 1
            total_count += 1
            current = current.previous_result

        return success_count / total_count if total_count > 0 else 0.0


async def ping_host(
    host: IPvAnyAddress,
    *,
    source: IPvAnyAddress | None = None,
    previous: PingResponse | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> PingResponse:
    """
    Ping a host once and return the result.

    Never raises: timeouts, invalid hosts, and unexpected errors are all
    logged and reported as an unsuccessful `PingResponse` rather than an
    exception, since this is meant to run unattended in a background task.

    Parameters
    ----------
    host : IPvAnyAddress
        The host to ping.
    source : IPvAnyAddress | None, optional
        The source IP address to use for the ping request. If None, the
        system will pick one automatically.
    previous : PingResponse | None, optional
        The previous ping response for this host, if any, to chain onto the
        result for rolling status/summary purposes.
    timeout : int, optional
        The timeout for the ping request in seconds. Default is 15.
    """
    kwargs = {}
    if source is not None:
        kwargs["src_addr"] = str(source)

    try:
        match await ping(str(host), timeout=timeout, **kwargs):
            case float() as response_time:
                logger.debug(
                    "Ping to host {host} succeeded with response time {response_time:.3f}s.",
                    host=host,
                    response_time=response_time,
                )
                return PingResponse(
                    host=host, rtt=response_time, previous_result=cast(Any, previous)
                )
            case None:
                logger.warning(
                    "Ping to host {host} timed out after {timeout}s.",
                    host=host,
                    timeout=timeout,
                )
                return PingResponse(
                    host=host, rtt=None, previous_result=cast(Any, previous)
                )
            case False:
                raise RuntimeError("Host may not be valid.")
            case _:
                raise RuntimeError("Unexpected ping response.")

    except Exception as exc:  # noqa: BLE001 - errors are reported, not raised.
        logger.error("Error pinging host {host}: {error}", host=host, error=str(exc))
        return PingResponse(host=host, rtt=None, previous_result=cast(Any, previous))


async def recurring_ping_host(
    host: IPvAnyAddress,
    *,
    history: int = DEFAULT_HISTORY,
    source: IPvAnyAddress | None = None,
    min_interval: float = DEFAULT_MIN_INTERVAL,
    timeout: int = DEFAULT_TIMEOUT,
) -> AsyncGenerator[PingResponse]:
    """
    Ping a host repeatedly and yield each result as it becomes available.

    Intended to be driven from a background task started in a
    :class:`~..frame.protocols.CanGenerateFrame`'s `context()` (not from its
    per-cycle `update()`), e.g. to keep a "last known connectivity" reading
    available for `_render` without blocking the render loop on the network.

    This runs forever; cancel the enclosing task to stop it.

    Parameters
    ----------
    host : IPvAnyAddress
        The host to ping.
    history : int, optional
        The maximum number of previous results to keep chained. Default is 10.
    source : IPvAnyAddress | None, optional
        The source IP address to use for the ping requests. If None, the
        system will pick one automatically.
    min_interval : float, optional
        The minimum interval between consecutive ping requests in seconds,
        regardless of how quickly each ping resolves. Default is 2.
    timeout : int, optional
        The timeout for each ping request in seconds. Default is 15.

    Yields
    ------
    PingResponse
        The result of each ping attempt, chained to the results before it.
    """
    result: PingResponse | None = None

    while True:
        async with wait_at_least(min_interval):
            response = await ping_host(
                host, previous=result, timeout=timeout, source=source
            )
            response.prune_chain(max_length=history)

            yield response

        result = response
