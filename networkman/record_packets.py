from typing import Any

import polars as pl
from loguru import logger
from nfstream import NFStreamer
from nfstream.flow import NFlow
from polars.dataframe.frame import DataFrame

from networkman.config import OUTPUT_DIR, OUTPUT_FILEPATH
from networkman.constants import PROTOCOL_NAMES

SOURCE: str = "enp34s0"
logger.info(f"Capturing flows from '{SOURCE}'")


# https://www.nfstream.org/docs/api#nfstreamer
my_streamer: NFStreamer = NFStreamer(
    source=SOURCE,
    promiscuous_mode=False,
    n_dissections=20,
    n_meters=1,
    max_nflows=100,
    active_timeout=30,
    idle_timeout=5,
    system_visibility_mode=0,
)


# Main capture loop
captured_flows: list[Any] = []
flow_keys: list[str] | None = None

for flow in my_streamer:
    flow: NFlow
    logger.info(f"\tSaving flow {flow.id}")

    # All keys are same for every flow, we just need to set it once
    if not flow_keys:
        flow_keys: list[str] = flow.keys()
        flow_keys.extend(["host_pair", "conversation_key"])
    flow_values: list[Any] = flow.values()

    # Construct host pair
    endpoint_a: str = f"{flow.src_ip}|{flow.src_port}"
    endpoint_b: str = f"{flow.dst_ip}|{flow.dst_port}"

    left, right = endpoint_a, endpoint_b
    if endpoint_b > endpoint_a:
        left, right = endpoint_b, endpoint_a

    # Remove port number for host pair
    host_pair: str = f"{left.split('|')[0]}<->{right.split('|')[0]}"
    logger.debug(f"{host_pair=}")

    # Construct conversation key
    conversation_key = f"{left}<->{right}/{flow.protocol}/{flow.vlan_id}"
    if flow.tunnel_id:
        conversation_key += f"/{flow.tunnel_id}"
    logger.debug(f"{conversation_key=}")

    flow_values.extend([host_pair, conversation_key])
    captured_flows.append(flow_values)
logger.info("\nAll flows captured, now saving data...")


# Construct dataframe
df: pl.DataFrame = pl.DataFrame(captured_flows, schema=flow_keys, orient="row")

# Humanized version of protocol number
df: DataFrame = df.with_columns(
    pl.col("protocol")
    .replace_strict(PROTOCOL_NAMES, default=None, return_dtype=pl.String)
    .alias("protocol")
)

# Replace empty string with None, for better statistics
df = df.with_columns(pl.col(pl.String).replace("", None))

# Save dataframe
df.write_csv(OUTPUT_DIR / OUTPUT_FILEPATH, separator=";")
logger.info(f"Data saved to {OUTPUT_FILEPATH}!")

# unix_time_cols: list[str] = [\"bidirectional_first_seen_ms\", \"bidirectional_last_seen_ms\", \"src2dst_first_seen_ms\", \"src2dst_last_seen_ms\", \"dst2src_first_seen_ms\", \"dst2src_last_seen_ms\"]\n,
# df.select(pl.col([unix_time_cols]))
