from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv4Network, IPv6Address, ip_address
from typing import TYPE_CHECKING

from sqlalchemy import Table, func, insert, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from networkman.config import LAN_NETWORKS
from networkman.constants import PROTOCOL_NAMES, FlowApplicationConfidence
from networkman.db.models import Address, CaptureRun, Device, DeviceAddress, Flow

if TYPE_CHECKING:
    # Type-only, so the backend can import finish_run without NFStream installed.
    from nfstream.flow import NFlow


def is_lan_address(address: IPv4Address | IPv6Address) -> bool:
    """Return whether an address is inside one of the LAN networks."""
    return any(address in network for network in LAN_NETWORKS)


def is_group_address(address: IPv4Address | IPv6Address) -> bool:
    """Return whether an address is multicast or broadcast.

    Group addresses have no owning device, so their MAC is not recorded.

    Args:
        address: Parsed source or destination IP address.

    Returns:
        True for multicast, the limited broadcast, or a LAN subnet broadcast.
    """
    if address.is_multicast or address == IPv4Address("255.255.255.255"):
        return True
    return any(
        isinstance(network, IPv4Network) and address == network.broadcast_address
        for network in LAN_NETWORKS
    )


def is_lan_hostname_lookup(flow: NFlow) -> bool:
    """Return whether a flow is a reverse DNS lookup of a LAN IPv4 address.

    The backend looks up device hostnames this way every few minutes. Capturing on
    the desktop, those lookups come from the desktop itself, so they are left out
    of the stored flows. Another program on the desktop that looks up a LAN
    address the same way is left out too.

    Args:
        flow: Expired NFStream flow.

    Returns:
        True when the flow asks for ``<reversed LAN IPv4>.in-addr.arpa``.
    """
    name: str = flow.requested_server_name.lower().removesuffix(".")
    if not name.endswith(".in-addr.arpa") or not flow.application_name.startswith(
        "DNS"
    ):
        return False
    octets = name.removesuffix(".in-addr.arpa").split(".")
    try:
        address = IPv4Address(".".join(reversed(octets)))
    except ValueError:
        return False  # A whole network such as 8.168.192.in-addr.arpa.
    return is_lan_address(address)


def note_seen[K](
    seen: dict[K, tuple[datetime, datetime]],
    key: K,
    first: datetime,
    last: datetime,
) -> None:
    """Widen the first and last seen window kept for a key in this batch.

    Args:
        seen: Windows collected so far, keyed by row primary key.
        key: Primary key of the row observed in this flow.
        first: First-seen timestamp of the flow.
        last: Last-seen timestamp of the flow.
    """
    if key in seen:
        seen_first, seen_last = seen[key]
        seen[key] = (min(seen_first, first), max(seen_last, last))
    else:
        seen[key] = (first, last)


def upsert_seen(session: Session, table: Table, rows: list[dict[str, object]]) -> None:
    """Insert rows, or widen first_seen and last_seen on rows already stored.

    Args:
        session: Session to execute the statement in.
        table: Table with first_seen and last_seen columns and a primary key.
        rows: Rows to insert, keyed by column name.
    """
    if not rows:
        return
    insert_stmt = sqlite_insert(table).values(rows)
    session.execute(
        insert_stmt.on_conflict_do_update(
            index_elements=list(table.primary_key.columns),
            set_={
                "first_seen": func.min(
                    table.c.first_seen, insert_stmt.excluded.first_seen
                ),
                "last_seen": func.max(
                    table.c.last_seen, insert_stmt.excluded.last_seen
                ),
            },
        )
    )


def confidence_name(confidence: int) -> str:
    """Return the stored name for an nDPI confidence value.

    A value from a newer nDPI is stored as its number, so it cannot stop a capture.
    """
    try:
        return FlowApplicationConfidence(confidence).name
    except ValueError:
        return str(confidence)


def write_batch(session: Session, run_id: int, flows: list[NFlow]) -> None:
    """Write one batch of expired flows, with their addresses and devices.

    Args:
        session: Database session for this batch.
        run_id: Capture run that produced the flows.
        flows: Expired NFStream flows to store.
    """
    flows = [flow for flow in flows if not is_lan_hostname_lookup(flow)]
    if not flows:
        return

    recorded_at: datetime = datetime.now(UTC)
    addresses: dict[str, tuple[int, str]] = {}
    devices: dict[str, tuple[datetime, datetime]] = {}
    device_addresses: dict[tuple[str, str], tuple[datetime, datetime]] = {}
    database_flows: list[dict[str, object]] = []

    for flow in flows:
        first_seen: datetime = datetime.fromtimestamp(
            flow.bidirectional_first_seen_ms / 1000, tz=UTC
        )
        last_seen: datetime = datetime.fromtimestamp(
            flow.bidirectional_last_seen_ms / 1000, tz=UTC
        )
        # Without system visibility mode, NFStream does not set the process fields.
        process_pid: int = getattr(flow, "system_process_pid", -1)

        for ip_text, mac_text in (
            (flow.src_ip, flow.src_mac),
            (flow.dst_ip, flow.dst_mac),
        ):
            address: IPv4Address | IPv6Address = ip_address(ip_text)
            is_group: bool = is_group_address(address)
            is_lan: bool = is_group or is_lan_address(address)
            addresses[ip_text] = (address.version, "lan" if is_lan else "remote")

            if is_lan and not is_group:
                note_seen(devices, mac_text, first_seen, last_seen)
                note_seen(
                    device_addresses,
                    (mac_text, ip_text),
                    first_seen,
                    last_seen,
                )

        database_flows.append(
            {
                "capture_run_id": run_id,
                "nfstream_id": flow.id,
                "recorded_at": recorded_at,
                "src_ip": flow.src_ip,
                "src_port": flow.src_port,
                "src_mac": flow.src_mac,
                "dst_ip": flow.dst_ip,
                "dst_port": flow.dst_port,
                "dst_mac": flow.dst_mac,
                "protocol": PROTOCOL_NAMES[flow.protocol],
                "first_seen": first_seen,
                "last_seen": last_seen,
                "ip_version": flow.ip_version,
                "bidirectional_duration_ms": flow.bidirectional_duration_ms,
                "bidirectional_packets": flow.bidirectional_packets,
                "bidirectional_bytes": flow.bidirectional_bytes,
                "src2dst_packets": flow.src2dst_packets,
                "src2dst_bytes": flow.src2dst_bytes,
                "dst2src_packets": flow.dst2src_packets,
                "dst2src_bytes": flow.dst2src_bytes,
                # NFStream reports "not seen" as "" and a pid of -1; store NULL.
                "application_name": flow.application_name or None,
                "application_category_name": flow.application_category_name or None,
                "application_is_guessed": bool(flow.application_is_guessed),
                "application_confidence": confidence_name(flow.application_confidence),
                "requested_server_name": flow.requested_server_name or None,
                "client_fingerprint": flow.client_fingerprint or None,
                "server_fingerprint": flow.server_fingerprint or None,
                "user_agent": flow.user_agent or None,
                "content_type": flow.content_type or None,
                "system_process_name": getattr(flow, "system_process_name", "") or None,
                "system_process_pid": process_pid if process_pid >= 0 else None,
            }
        )

    session.execute(
        sqlite_insert(Address.__table__)
        .values(
            [
                {"ip_address": ip, "ip_version": version, "scope": scope}
                for ip, (version, scope) in addresses.items()
            ]
        )
        .on_conflict_do_nothing(index_elements=[Address.ip_address])
    )
    upsert_seen(
        session,
        Device.__table__,
        [
            {"mac_address": mac, "first_seen": first, "last_seen": last}
            for mac, (first, last) in devices.items()
        ],
    )
    upsert_seen(
        session,
        DeviceAddress.__table__,
        [
            {
                "mac_address": mac,
                "ip_address": ip,
                "first_seen": first,
                "last_seen": last,
            }
            for (mac, ip), (first, last) in device_addresses.items()
        ],
    )
    session.execute(insert(Flow), database_flows)
    session.execute(
        update(CaptureRun)
        .where(CaptureRun.id == run_id)
        .values(flow_count=CaptureRun.flow_count + len(flows))
    )


def finish_run(
    session: Session,
    run_id: int,
    status: str,
    error: str | None,
) -> None:
    """Record the final status and stop time for a capture run.

    Args:
        session: Database session for the final update.
        run_id: Capture run to finish.
        status: Final run status.
        error: Captured exception details, or ``None`` on normal stop.

    Raises:
        LookupError: If the capture run does not exist.
    """
    capture_run = session.get(CaptureRun, run_id)
    if capture_run is None:
        raise LookupError(f"Capture run {run_id} was not found.")

    capture_run.status = status
    capture_run.error = error
    capture_run.stopped_at = datetime.now(UTC)
