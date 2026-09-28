import sqlite3

import polars as pl
from adbc_driver_sqlite import dbapi

from .db import read_dataframe, write_dataframe

FLOW_SCHEMA = {
    "src_ip": pl.String,
    "src_port": pl.Int64,
    "src_mac": pl.String,
    "dst_ip": pl.String,
    "dst_port": pl.Int64,
    "dst_mac": pl.String,
    "protocol": pl.String,
    "bidirectional_first_seen": pl.String,
    "bidirectional_last_seen": pl.String,
}


def insert_flow(conn: dbapi.AdbcSqliteConnection, **sql_params: object) -> None:
    """Insert one flow, building a DataFrame before writing it."""
    flow = pl.DataFrame(
        {column: [sql_params[column]] for column in FLOW_SCHEMA},
        schema=FLOW_SCHEMA,
    )
    _ = write_dataframe(conn, flow, "flows")


def select_flows(conn: sqlite3.Connection, **sql_params: object) -> pl.DataFrame:
    """Select flows as a Polars DataFrame."""
    return read_dataframe(conn, "select_flows.sql", **sql_params)
