import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from loguru import logger
from sqlalchemy import update

from networkman.db import SessionFactory
from networkman.db.models import Device
from networkman.db.queries import query_get_hostname_targets

# Only addresses seen this recently are looked up, so the device surely still holds
# its DHCP lease. The router forgets the name of an expired lease, and can give the
# address to another device.
HOSTNAME_LOOKUP_WINDOW: timedelta = timedelta(minutes=30)


def reverse_lookup(ip: str) -> str | None:
    """Return the name the system resolver gives for an IP address.

    On a home network the router answers these lookups for its DHCP clients, with
    the name each device sent when it got its address.

    Args:
        ip: IP address to look up.

    Returns:
        The hostname, or ``None`` when the resolver has no name for the address.

    Raises:
        OSError: If the lookup itself fails, for example on a timeout.
    """
    try:
        hostname, _ = socket.getnameinfo((ip, 0), socket.NI_NAMEREQD)
    except socket.gaierror as exc:
        if exc.errno == socket.EAI_NONAME:
            return None
        raise
    return hostname


def _lookup(target: tuple[str, str]) -> tuple[str, str | None] | None:
    """Look up one target, logging and skipping failed lookups."""
    mac, ip = target
    try:
        return mac, reverse_lookup(ip)
    except OSError as exc:
        logger.warning(f"Reverse DNS lookup of {ip} failed: {exc}")
        return None


def refresh_hostnames() -> None:
    """Look up the hostname of every recently seen device and store it.

    A device whose lookup fails keeps the hostname it had.
    """
    since = datetime.now(UTC) - HOSTNAME_LOOKUP_WINDOW
    with SessionFactory() as session:
        targets = query_get_hostname_targets(session, since)
    if not targets:
        return

    # Lookups wait on the network, so run them side by side.
    with ThreadPoolExecutor(max_workers=16) as executor:
        results = [result for result in executor.map(_lookup, targets) if result]

    with SessionFactory.begin() as session:
        for mac, hostname in results:
            session.execute(
                update(Device)
                .where(Device.mac_address == mac)
                .values(hostname=hostname)
            )
