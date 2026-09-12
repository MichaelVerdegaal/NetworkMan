from nfstream.flow import NFlow


from typing import Any

import polars as pl
from loguru import logger
from nfstream import NFStreamer
from nfstream.flow import NFlow
from polars.dataframe.frame import DataFrame

from networkman.config import OUTPUT_DIR, OUTPUT_FILEPATH
from networkman.constants import DATETIME_COLS, PROTOCOL_NAMES

SOURCE: str = "enp34s0"
MAX_NFLOWS: int = 100
N_METERS: int = 1
N_DISSECTIONS: int = 1
ACTIVE_TIMEOUT_S = 60
IDLE_TIMEOUT_S = 5
PROMISCUOUS_MODE_ENABLED: bool = False
SYSTEM_PROCESS_MAPPING: bool = True

# https://www.nfstream.org/docs/api#nfstreamer
logger.info(f"Capturing flows from '{SOURCE}'")
my_streamer: NFStreamer = NFStreamer(
    source=SOURCE,
    promiscuous_mode=PROMISCUOUS_MODE_ENABLED,
    n_dissections=N_DISSECTIONS,
    n_meters=N_METERS,
    max_nflows=MAX_NFLOWS,
    active_timeout=ACTIVE_TIMEOUT_S,
    idle_timeout=IDLE_TIMEOUT_S,
    system_visibility_mode=1 if True else 0,
)


# Custom flow wrapper class
class FlowPlus:
    def __init__(self, flow: NFlow):
        self.flow: NFlow = flow

        # TODO: 
        self.flow_dict_original = ...
        self.flow_keys_new = ...
        self.flow_values_new = ...

    def __dict__(self) -> dict[str, Any]:
        flow_keys: list[str] = self.flow.keys()
        flow_values: list[Any] = self.flow.values()
        return {k:v for k, v in zip(flow_keys, flow_values)}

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
    endpoint_a: str = f"{flow.src_ip}|{flow.sjrc_port}"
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

# Convert Unix timestamp columns to human-readable datetime format
df = df.with_columns(pl.col(DATETIME_COLS).cast(pl.Datetime("ms", "Europe/Amsterdam")))

# Replace empty string with None, for better statistics
df = df.with_columns(pl.col(pl.String).replace("", None))

# Save dataframe
df.write_parquet(OUTPUT_DIR / OUTPUT_FILEPATH)
logger.info(f"Data saved to {OUTPUT_FILEPATH}!")
