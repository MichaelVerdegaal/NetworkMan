import sqlite3

import polars as pl

from .db import insert_query, read_sql_file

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


def insert_flow(conn: sqlite3.Connection, **sql_params: object) -> None:
    """Function that inserts new flow into database with parameters"""
    insert_query(conn, "insert_flows.sql", **sql_params)


def select_flows(conn: sqlite3.Connection, **sql_params: object) -> pl.DataFrame:
    """Select flows as a Polars DataFrame."""
    query: str = read_sql_file("select_flows.sql")
    df: pl.DataFrame = pl.read_database(
        query=query,
        connection=conn,
        execute_options={"parameters": sql_params},
    )
    return df
