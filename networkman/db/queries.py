import sqlite3

import polars as pl

from .db import insert_query, read_sql_file


def insert_flow(conn: sqlite3.Connection, **sql_params: object) -> None:
    """Function that inserts new flow into database with parameters"""
    insert_query(conn, "insert_flows.sql", **sql_params)


def select_flows(conn: sqlite3.Connection, **sql_params: object) -> pl.DataFrame:
    """Function that selects all flows from the database"""
    return pl.read_database(
        query=read_sql_file("select_flows.sql"),
        connection=conn,
        execute_options={"parameters": sql_params},
    )
