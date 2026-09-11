from collections.abc import Iterable
from ipaddress import IPv4Address, IPv6Address

import netifaces

from ..logger import logger


def get_ip_addresses(
    interfaces: Iterable[str],
) -> dict[str, IPv4Address | IPv6Address | None]:
    """
    Get the IP addresses for the specified network interfaces.

    Parameters
    ----------
    interfaces : Iterable[str]
        An iterable of network interface names.

    Returns
    -------
    dict[str, IPv4Address | IPv6Address | None]
        A dictionary mapping each interface name to its corresponding IP address.
        If an interface does not have an IP address, it will be mapped to None.
    """
    ip_addresses: dict[str, IPv4Address | IPv6Address | None] = {}

    for interface in interfaces:
        try:
            addresses = netifaces.ifaddresses(interface)
            ipv4_info = addresses.get(netifaces.AF_INET)
            ipv6_info = addresses.get(netifaces.AF_INET6)

            if ipv4_info:
                ip_addresses[interface] = IPv4Address(ipv4_info[0]["addr"])
            elif ipv6_info:
                ip_addresses[interface] = IPv6Address(ipv6_info[0]["addr"])
            else:
                ip_addresses[interface] = None
        except ValueError:
            # Handle the case where the interface does not exist or is invalid
            logger.error(
                "Invalid network interface: {interface!r}. It may not exist or be down.",
                interface=interface,
            )
            ip_addresses[interface] = None

    return ip_addresses
