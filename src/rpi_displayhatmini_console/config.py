import os
from collections.abc import Callable
from typing import TypeVar, cast, overload

import netifaces
from pydantic import IPvAnyAddress, TypeAdapter

E = TypeVar("E")


@overload
def split_env(
    env_var: str, *, sep: str = ",", transform: None = ...
) -> list[str] | None: ...


@overload
def split_env(
    env_var: str, *, sep: str = ",", transform: Callable[[str], E]
) -> list[E] | None: ...


def split_env(
    env_var: str, *, sep: str = ",", transform: Callable[[str], E] | None = None
) -> list[E] | list[str] | None:
    """
    Split an environment variable into a list of strings, using the OS-specific
    path separator.

    Parameters
    ----------
    env_var : str
        The name of the environment variable to split.

    Returns
    -------
    list[str] | None
        A list of strings obtained by splitting the environment variable's value,
        or None if the environment variable is not set.
    """
    value = os.environ.get(env_var)
    if value is None:
        return None

    items = [stripped for _ in value.split(sep) if (stripped := _.strip())]

    if transform is not None:
        return [transform(item) for item in items]

    return items


NET_INTERFACES: list[str] = split_env("NET_INTERFACES", sep=",", transform=str) or [
    interface
    for interface in netifaces.interfaces()
    if not (
        interface.startswith("lo")
        or interface.startswith("docker")
        or interface.startswith("veth")
        or interface.startswith("br")
        or interface.startswith("virbr")
        or interface.startswith("vmnet")
    )
]
"""
List of network interfaces to be used by the application.
If the NET_INTERFACES environment variable is set, it will be split into a list.
Otherwise, the list of interfaces will be obtained from netifaces.interfaces().
"""

PING_HOSTS: list[IPvAnyAddress] = split_env(
    "PING_HOSTS",
    sep=",",
    transform=cast(Callable[[str], IPvAnyAddress], IPvAnyAddress),
) or [TypeAdapter(IPvAnyAddress).validate_python(s) for s in ["1.1.1.1", "8.8.8.8"]]
"""
List of hosts to periodically ping as internet connectivity health checks.
If the PING_HOSTS environment variable is set, it will be split and each
entry validated/parsed as an IP address. Otherwise, defaults to Cloudflare's
and Google's public DNS resolvers.
"""
