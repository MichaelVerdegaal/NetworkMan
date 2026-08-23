from collections.abc import Sequence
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
    categories: Sequence[str] = (),
    protocols: Sequence[str] = (),
    ip_versions: Sequence[int] = (),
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
        categories: nDPI app categories to keep. Empty keeps every category.
        protocols: Transport protocols to keep, such as ``"TCP"``. Empty keeps all.
        ip_versions: IP versions to keep, 4 or 6. Empty keeps both.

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
    if categories:
        query = query.where(Flow.application_category_name.in_(categories))
    if protocols:
        query = query.where(Flow.protocol.in_(protocols))
    if ip_versions:
        query = query.where(Flow.ip_version.in_(ip_versions))

    query = query.limit(limit)
    flow_records = session.execute(query).all()
    return [(flow, src_mac, dst_mac) for flow, src_mac, dst_mac in flow_records]


@dataclass(frozen=True)
class FlowFilterOptions:
    """The app categories and protocols that occur in the flows, sorted by name."""

    categories: list[str]
    protocols: list[str]


def query_get_flow_filter_options(session: Session) -> FlowFilterOptions:
    """Return the values the Flows page offers as filters.

    Args:
        session: Database session.

    Returns:
        Every app category and protocol found in the flows.
    """
    categories = session.scalars(
        select(Flow.application_category_name)
        .where(Flow.application_category_name.is_not(None))
        .distinct()
        .order_by(Flow.application_category_name)
    ).all()
    protocols = session.scalars(
        select(Flow.protocol).distinct().order_by(Flow.protocol)
    ).all()
    return FlowFilterOptions(categories=list(categories), protocols=list(protocols))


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
    count flows to an internet address, which the device must have started since
    internet addresses have no owner, and leave out DNS lookups so a domain does not
    count twice. Processes are only known for flows of the capturing machine.

    Args:
        session: Database session.
        mac: Device MAC address.
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.
        limit: Maximum number of domains, apps and processes each.

    Returns:
        The device's activity, with each top list sorted by bytes, then flows.
    """
    device_ips = select(DeviceAddress.ip_address).where(
        DeviceAddress.mac_address == mac
    )
    device_flow = [
        # The IP check is cheap, so the per-flow owner lookups only run on its matches.
        or_(Flow.src_ip.in_(device_ips), Flow.dst_ip.in_(device_ips)),
        or_(
            _device_mac_at_flow_start(Flow.src_ip) == mac,
            _device_mac_at_flow_start(Flow.dst_ip) == mac,
        ),
    ]
    if start is not None:
        device_flow.append(Flow.first_seen >= start)
    if end is not None:
        device_flow.append(Flow.first_seen < end)

    flow_count, total_bytes, first_seen, last_seen = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Flow.bidirectional_bytes), 0),
            func.min(Flow.first_seen),
            func.max(Flow.last_seen),
        ).where(*device_flow)
    ).one()

    def top(
        *keys: ColumnElement[str | None], where: list[ColumnElement[bool]]
    ) -> list[TopEntry]:
        flows = func.count()
        flow_bytes = func.sum(Flow.bidirectional_bytes)
        rows = session.execute(
            select(*keys, flows, flow_bytes)
            .where(*device_flow, *where)
            .group_by(*keys)
            .order_by(flow_bytes.desc(), flows.desc())
            .limit(limit)
        ).all()
        entries: list[TopEntry] = []
        for *names, count, size in rows:
            category = names[1] if len(names) > 1 else None
            entries.append(TopEntry(names[0], count, size, category))
        return entries

    return DeviceActivity(
        flow_count=flow_count,
        total_bytes=total_bytes,
        first_seen=first_seen,
        last_seen=last_seen,
        top_domains=top(
            Flow.requested_server_name,
            where=[
                Flow.requested_server_name.is_not(None),
                Flow.dst_ip.in_(
                    select(Address.ip_address).where(Address.scope == "remote")
                ),
                # nDPI names DNS lookups "DNS" or "DNS.<service>".
                func.coalesce(Flow.application_name, "") != "DNS",
                func.coalesce(Flow.application_name, "").not_like("DNS.%"),
            ],
        ),
        top_apps=top(Flow.application_name, Flow.application_category_name, where=[]),
        top_processes=top(
            Flow.system_process_name, where=[Flow.system_process_name.is_not(None)]
        ),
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
