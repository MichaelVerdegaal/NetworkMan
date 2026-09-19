from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from loguru import logger
from nfstream import NFStreamer
from nfstream.flow import NFlow

from networkman.capture import init_streamer
from networkman.config import OUTPUT_DIR
from networkman.constants import FLOW_DATETIME_COLS, FLOW_STRING_COLUMNS, PROTOCOL_NAMES

# Constants
SOURCE: str = (OUTPUT_DIR / "capture.pcap").as_posix()
# SOURCE: str = "enp34s0"
TIMEZONE: ZoneInfo = ZoneInfo("UTC")

# Main capture loop
my_streamer: NFStreamer = init_streamer(
    capture_source=SOURCE, system_visibility_mode=True
)
logger.info(f"Capturing flows from'{SOURCE}'")

for flow in my_streamer:
    flow: NFlow
    logger.info(f"\tSaving flow {flow.id}")

    # All keys are same for every flow, we just need to set it once
    flow_keys: list[str] = flow.keys()
    flow_values: list[Any] = flow.values()
    flow_dict: dict[str, Any] = dict(zip(flow_keys, flow_values, strict=True))

    # Make protocol human readable
    flow_dict["protocol"] = PROTOCOL_NAMES[flow_dict["protocol"]]

    # Cast Unix timestamp columns to human readable datetime format
    for colname in flow_dict.keys() & FLOW_DATETIME_COLS:
        flow_dict[colname] = datetime.fromtimestamp(
            flow_dict[colname] / 1000, tz=TIMEZONE
        )

    # Set empty string values to None
    for colname in flow_dict.keys() & FLOW_STRING_COLUMNS:
        if not flow_dict[colname]:
            flow_dict[colname] = None

    print(flow_dict)
