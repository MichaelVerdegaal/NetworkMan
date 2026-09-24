import sqlite3
from typing import Any

from .db import insert_query


def insert_flow(conn: sqlite3.Connection, **sql_params) -> None:
    """Function that inserts new flow into database with parameters"""
    insert_query(conn, "insert_flows.sql", **sql_params)


def select_flows(conn: sqlite3.Connection, **sql_params) -> list[tuple[Any, ...]]:
    """Function that selects all flows from the database"""
    from .db import select_query

    return select_query(conn, "select_flows.sql", **sql_params)
