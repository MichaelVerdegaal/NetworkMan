from contextlib import closing
from datetime import datetime
from typing import Annotated, Any

import polars as pl
from fastapi import FastAPI, Query
from pydantic import BaseModel

from networkman.db import get_connection, select_flows


class Flow(BaseModel):
    src_ip: Annotated[str, "Source IP address"]
    src_port: Annotated[int, "Source port number"]
    src_mac: Annotated[str, "Source MAC address"]
    dst_ip: Annotated[str, "Destination IP address"]
    dst_port: Annotated[int, "Destination port number"]
    dst_mac: Annotated[str, "Destination MAC address"]
    protocol: Annotated[str, "Protocol used"]
    bidirectional_first_seen: Annotated[datetime, "Datetime of first packet in flow"]
    bidirectional_last_seen: Annotated[datetime, "Datetime of last packet in flow"]


app = FastAPI()


@app.get("/flows")
def get_flows(
    q: Annotated[str | None, Query(max_length=50)] = None,
) -> dict[str, list[dict[str, Any]]]:
    print(q)
    with closing(get_connection()) as conn:
        flows: pl.DataFrame = select_flows(conn, src_ip="192%", dst_ip="192%")
        x = flows.to_dicts()
        print(x)
        return {"flows": x}
