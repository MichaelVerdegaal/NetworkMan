from typing import Any

import polars as pl
from nfstream import NFStreamer
from nfstream.flow import NFlow

SOURCE: str = "enp34s0"
print(f"Capturing flows from '{SOURCE}'")

# https://www.nfstream.org/docs/api#nfstreamer
my_streamer: NFStreamer = NFStreamer(
    source=SOURCE,
    promiscuous_mode=False,
    n_dissections=20,
    n_meters=1,
    max_nflows=50,
    active_timeout=30,
    idle_timeout=5,
)

capture_list: list[pl.DataFrame] = []
flow_keys: list[str] | None = None

for flow in my_streamer:
    flow: NFlow

    # All keys are same for every flow (we don't modify NFStreamer halfway through)
    if not flow_keys:
        flow_keys: list[str] = flow.keys()
    flow_values: list[Any] = flow.values()

    # Construct dataframe
    df: pl.DataFrame = pl.DataFrame(flow_values, schema=flow_keys)

    # Humanized version of protocol number
    df = df.with_columns(pl.select("protocol").)