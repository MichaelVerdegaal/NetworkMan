from datetime import UTC, datetime
from ipaddress import IPv4Address, IPv4Network, IPv6Address, ip_address
from typing import Any

import polars as pl
from loguru import logger
from nfstream import NFStreamer
from nfstream.flow import NFlow
from sqlalchemy import Table, func, insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from networkman.capture import init_streamer
from networkman.config import LAN_NETWORKS, OUTPUT_DIR
from networkman.constants import (
    FLOW_DATETIME_COLS,
    PROTOCOL_NAMES,
    FlowApplicationConfidence,
    FlowTunnelID,
)
from networkman.db import Address, Device, DeviceAddress, Flow, SessionFactory, init_db

# Set up database
init_db()

# Constants
SOURCE: str = (OUTPUT_DIR / "capture.pcap").as_posix()
# SOURCE: str = "enp34s0"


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


# Main capture loop
my_streamer: NFStreamer = init_streamer(
    capture_source=SOURCE, system_visibility_mode=True
)
logger.info(f"Capturing flows from'{SOURCE}'")

captured_flows: list[dict[str, Any]] = []
database_flows: list[dict[str, object]] = []
addresses: dict[str, tuple[int, str]] = {}
devices: dict[str, tuple[datetime, datetime]] = {}
device_addresses: dict[tuple[str, str], tuple[datetime, datetime]] = {}
for flow in my_streamer:
    flow: NFlow

    # All keys are same for every flow, we just need to set it once
    flow_keys: list[str] = flow.keys()
    flow_values: list[Any] = flow.values()
    flow_dict: dict[str, Any] = dict(zip(flow_keys, flow_values, strict=True))

    # Make protocol human readable
    flow_dict["protocol"] = PROTOCOL_NAMES[flow_dict["protocol"]]

    # Make application_confidence human readable
    flow_dict["application_confidence"] = FlowApplicationConfidence(
        flow_dict["application_confidence"]
    ).name

    # Make tunnel_id human readable
    flow_dict["tunnel_id"] = FlowTunnelID(flow_dict["tunnel_id"]).name

    # Cast Unix timestamp columns to human readable datetime format
    for colname in flow_dict.keys() & FLOW_DATETIME_COLS:
        timestamp_ms: Any = flow_dict.pop(colname)
        flow_dict[colname.removesuffix("_ms")] = datetime.fromtimestamp(
            timestamp_ms / 1000, tz=UTC
        )

    logger.info(f"\tCaptured flow {flow.id}")
    captured_flows.append(flow_dict)
    first_seen: datetime = flow_dict["bidirectional_first_seen"]
    last_seen: datetime = flow_dict["bidirectional_last_seen"]
    for ip_column, mac_column in (("src_ip", "src_mac"), ("dst_ip", "dst_mac")):
        ip_text: str = flow_dict[ip_column]
        address: IPv4Address | IPv6Address = ip_address(ip_text)
        is_group: bool = is_group_address(address)
        is_lan: bool = is_group or is_lan_address(address)
        addresses[ip_text] = (address.version, "lan" if is_lan else "remote")

        # A group address's MAC is the multicast or broadcast MAC, not a device.
        if is_lan and not is_group:
            mac_text: str = flow_dict[mac_column]
            note_seen(devices, mac_text, first_seen, last_seen)
            note_seen(device_addresses, (mac_text, ip_text), first_seen, last_seen)

    database_flows.append(
        {
            "src_ip": flow_dict["src_ip"],
            "src_port": flow_dict["src_port"],
            "src_mac": flow_dict["src_mac"],
            "dst_ip": flow_dict["dst_ip"],
            "dst_port": flow_dict["dst_port"],
            "dst_mac": flow_dict["dst_mac"],
            "protocol": flow_dict["protocol"],
            "first_seen": flow_dict["bidirectional_first_seen"],
            "last_seen": flow_dict["bidirectional_last_seen"],
        }
    )

df: pl.DataFrame = pl.DataFrame(captured_flows)
if database_flows:
    with SessionFactory.begin() as session:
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
logger.info(f"{df.describe()}")
