from .db import insert_query
import sqlite3


def insert_flow(conn: sqlite3.Connection, **sql_params) -> None:
    """Function that inserts new flow into database with parameters"""
    insert_query(conn, "insert_flows.sql", **sql_params)
