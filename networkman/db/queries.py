from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import ScalarSelect

from .models import Address, Device, DeviceAddress, Flow


def _device_mac_at_flow_start(ip_column: ColumnElement[str]) -> ScalarSelect[str]:
    """Return the unambiguous device MAC owning an IP at a flow's first-seen time.

    Args:
        ip_column: Flow endpoint IP expression.

    Returns:
        A scalar subquery returning the matching MAC, or ``None`` when no unique
        device owns the IP at that time.
    """
    return (
        select(func.min(DeviceAddress.mac_address))
        .where(
            DeviceAddress.ip_address == ip_column,
            DeviceAddress.first_seen <= Flow.first_seen,
            DeviceAddress.last_seen >= Flow.first_seen,
        )
        .having(func.count() == 1)
        .scalar_subquery()
    )


def query_get_flows(
    session: Session,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 100,
    mac: str | None = None,
) -> list[tuple[Flow, str | None, str | None]]:
    """Query Flows table

    Ordered by Flows first-seen timestamp in descending order. Limited to 100 records
    by default.

    Args:
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.
        limit: Maximum number of records to return.
        mac: Optional device MAC; match flows where either endpoint IP was owned by
            that device when the flow was first observed.

    Returns:
        Flow records with resolved source and destination device MACs. An endpoint
        MAC is ``None`` when its IP has no unique owner at the flow's first-seen time.
    """
    src_device_mac = _device_mac_at_flow_start(Flow.src_ip).label("src_device_mac")
    dst_device_mac = _device_mac_at_flow_start(Flow.dst_ip).label("dst_device_mac")
    query = select(Flow, src_device_mac, dst_device_mac).order_by(
        Flow.first_seen.desc()
    )

    # Filter date-range
    if start is not None:
        query = query.where(Flow.first_seen >= start)
    if end is not None:
        query = query.where(Flow.first_seen < end)
    if mac is not None:
        query = query.where(or_(src_device_mac == mac, dst_device_mac == mac))

    query = query.limit(limit)
    flow_records = session.execute(query).all()
    return [(flow, src_mac, dst_mac) for flow, src_mac, dst_mac in flow_records]


@dataclass(frozen=True)
class TopEntry:
    """A domain, app or process, with the flows and bytes it accounts for."""

    name: str | None
    flow_count: int
    total_bytes: int
    # Only set for apps: nDPI's category of the app.
    category: str | None = None


@dataclass(frozen=True)
class DeviceActivity:
    """What one device did in a time range."""

    flow_count: int
    total_bytes: int
    first_seen: datetime | None
    last_seen: datetime | None
    top_domains: list[TopEntry]
    top_apps: list[TopEntry]
    top_processes: list[TopEntry]


def _top_entries(
    totals: dict[tuple[str | None, str | None], list[int]], limit: int
) -> list[TopEntry]:
    """Return the entries with the most bytes, then the most flows."""
    ranked = sorted(totals.items(), key=lambda item: (-item[1][1], -item[1][0]))
    return [
        TopEntry(
            name=name, category=category, flow_count=flow_count, total_bytes=total_bytes
        )
        for (name, category), (flow_count, total_bytes) in ranked[:limit]
    ]


def query_get_device_activity(
    session: Session,
    mac: str,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 10,
) -> DeviceActivity:
    """Summarise the flows of one device: totals and the top domains, apps and processes.

    A flow belongs to the device when one of its endpoint IPs was owned by the
    device when the flow was first observed, as in ``query_get_flows``. Domains only
    count flows the device started to an internet address, so DNS lookups and local
    service names do not count twice. Processes are only known for flows of the
    capturing machine.

    Args:
        session: Database session.
        mac: Device MAC address.
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.
        limit: Maximum number of domains, apps and processes each.

    Returns:
        The device's activity, with each top list sorted by bytes.
    """
    src_device_mac = _device_mac_at_flow_start(Flow.src_ip)
    dst_device_mac = _device_mac_at_flow_start(Flow.dst_ip)
    device_ips = select(DeviceAddress.ip_address).where(
        DeviceAddress.mac_address == mac
    )
    query = (
        select(
            Flow.first_seen,
            Flow.last_seen,
            Flow.bidirectional_bytes,
            Flow.requested_server_name,
            Flow.application_name,
            Flow.application_category_name,
            Flow.system_process_name,
            (src_device_mac == mac).label("device_is_src"),
            Address.scope.label("dst_scope"),
        )
        .join(Address, Address.ip_address == Flow.dst_ip)
        # The IP check is cheap, so the per-flow owner lookups only run on its matches.
        .where(or_(Flow.src_ip.in_(device_ips), Flow.dst_ip.in_(device_ips)))
        .where(or_(src_device_mac == mac, dst_device_mac == mac))
    )
    if start is not None:
        query = query.where(Flow.first_seen >= start)
    if end is not None:
        query = query.where(Flow.first_seen < end)

    # Per key: [flow count, bytes].
    domains: dict[tuple[str | None, str | None], list[int]] = {}
    apps: dict[tuple[str | None, str | None], list[int]] = {}
    processes: dict[tuple[str | None, str | None], list[int]] = {}
    flow_count = 0
    total_bytes = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    for row in session.execute(query):
        flow_count += 1
        total_bytes += row.bidirectional_bytes
        first_seen = min(first_seen or row.first_seen, row.first_seen)
        last_seen = max(last_seen or row.last_seen, row.last_seen)
        keys = [(apps, (row.application_name, row.application_category_name))]
        if (
            row.device_is_src
            and row.requested_server_name
            and row.dst_scope == "remote"
        ):
            keys.append((domains, (row.requested_server_name, None)))
        if row.system_process_name:
            keys.append((processes, (row.system_process_name, None)))
        for totals, key in keys:
            counts = totals.setdefault(key, [0, 0])
            counts[0] += 1
            counts[1] += row.bidirectional_bytes

    return DeviceActivity(
        flow_count=flow_count,
        total_bytes=total_bytes,
        first_seen=first_seen,
        last_seen=last_seen,
        top_domains=_top_entries(domains, limit),
        top_apps=_top_entries(apps, limit),
        top_processes=_top_entries(processes, limit),
    )


def query_get_devices(session: Session, mac: str | None = None) -> list[Device]:
    """Query devices with the LAN addresses they held.

    Ordered by last-seen timestamp in descending order. Not limited: a home network
    has tens of devices, not thousands.

    Args:
        session: Database session.
        mac: Optional MAC address to return as the only device.

    Returns:
        A list of Device records, each with its addresses loaded
    """
    query = (
        select(Device)
        .options(selectinload(Device.addresses))
        .order_by(Device.last_seen.desc())
    )
    if mac is not None:
        query = query.where(Device.mac_address == mac)
    device_records = session.scalars(query).all()
    return device_records


def query_get_hostname_targets(
    session: Session, since: datetime
) -> list[tuple[str, str]]:
    """Return each device's current IPv4 address, to look up its hostname.

    A device is skipped when its newest IPv4 address was last seen before ``since``,
    or when another device has held that address since.

    Args:
        session: Database session.
        since: Oldest last-seen time of an address worth looking up.

    Returns:
        ``(mac_address, ip_address)`` pairs.
    """
    holdings = session.execute(
        select(DeviceAddress.mac_address, DeviceAddress.ip_address)
        .join(Address, Address.ip_address == DeviceAddress.ip_address)
        .where(Address.ip_version == 4, DeviceAddress.last_seen >= since)
        .order_by(DeviceAddress.last_seen)
    ).all()
    # Ordered oldest first, so the newest holding wins in both dictionaries.
    newest_ip_of_device: dict[str, str] = {}
    newest_device_of_ip: dict[str, str] = {}
    for mac, ip in holdings:
        newest_ip_of_device[mac] = ip
        newest_device_of_ip[ip] = mac
    return [
        (mac, ip)
        for mac, ip in newest_ip_of_device.items()
        if newest_device_of_ip[ip] == mac
    ]
