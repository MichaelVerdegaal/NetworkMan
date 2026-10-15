from datetime import UTC, datetime
from ipaddress import ip_address
from typing import Any

import polars as pl
from loguru import logger
from nfstream import NFStreamer
from nfstream.flow import NFlow
from sqlalchemy import insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from networkman.capture import init_streamer
from networkman.config import OUTPUT_DIR
from networkman.constants import (
    FLOW_DATETIME_COLS,
    PROTOCOL_NAMES,
    FlowApplicationConfidence,
    FlowTunnelID,
)
from networkman.db import Flow, Host, SessionFactory, init_db

# Set up database
init_db()

# Constants
SOURCE: str = (OUTPUT_DIR / "capture.pcap").as_posix()
# SOURCE: str = "enp34s0"

# Main capture loop
my_streamer: NFStreamer = init_streamer(
    capture_source=SOURCE, system_visibility_mode=True
)
logger.info(f"Capturing flows from'{SOURCE}'")

captured_flows: list[dict[str, Any]] = []
database_flows: list[dict[str, object]] = []
database_hosts: dict[tuple[str, str], str] = {}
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
    for ip_column, mac_column in (("src_ip", "src_mac"), ("dst_ip", "dst_mac")):
        host_ip: str = flow_dict[ip_column]
        host_mac: str = flow_dict[mac_column]
        address = ip_address(host_ip)
        database_hosts[(host_ip, host_mac)] = "global" if address.is_global else "local"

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
        host_insert = sqlite_insert(Host.__table__).values(
            [
                {
                    "ip_address": host_ip,
                    "mac_address": host_mac,
                    "host_type": host_type,
                }
                for (host_ip, host_mac), host_type in database_hosts.items()
            ]
        )
        session.execute(
            host_insert.on_conflict_do_nothing(
                index_elements=[Host.ip_address, Host.mac_address]
            )
        )
        session.execute(insert(Flow), database_flows)
logger.info(f"{df.describe()}")
