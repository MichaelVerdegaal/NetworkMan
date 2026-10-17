from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import ScalarSelect

from .models import Device, DeviceAddress, Flow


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
