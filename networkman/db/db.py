import sqlite3
from pathlib import Path

import polars as pl
from adbc_driver_sqlite import dbapi
from loguru import logger

from networkman.config import DB_PATH, QUERIES_PATH


def get_connection() -> sqlite3.Connection:
    """Get a new database connection with proper PRAGMA settings."""
    conn = sqlite3.connect(str(DB_PATH), autocommit=True)
    # Set outside a transaction, then switch autocommit to off
    _ = conn.execute("PRAGMA busy_timeout = 5000")
    _ = conn.execute("PRAGMA synchronous = NORMAL")
    _ = conn.execute("PRAGMA foreign_keys = ON")
    conn.autocommit = False
    return conn


def get_write_connection() -> dbapi.AdbcSqliteConnection:
    """Open an ADBC SQLite connection for Polars database writes."""
    conn = dbapi.connect(str(DB_PATH))
    cursor = conn.cursor()
    try:
        _ = cursor.execute("PRAGMA busy_timeout = 5000")
    finally:
        cursor.close()
    return conn


def read_sql_file(filename: str) -> str:
    """Read the contents of a SQL file from the queries directory."""
    if not QUERIES_PATH.exists():
        raise FileNotFoundError(f"Query file {filename} not found.")
    filepath: Path = QUERIES_PATH / filename
    with open(filepath) as f:
        return f.read()


def read_dataframe(
    conn: sqlite3.Connection, sql_file: str, **sql_params: object
) -> pl.DataFrame:
    """Read a SQL query into a Polars DataFrame."""
    return pl.read_database(
        query=read_sql_file(sql_file),
        connection=conn,
        execute_options={"parameters": sql_params},
    )


def write_dataframe(
    conn: dbapi.AdbcSqliteConnection, dataframe: pl.DataFrame, table_name: str
) -> int:
    """Append a Polars DataFrame to an existing database table."""
    return dataframe.write_database(
        table_name=table_name,
        connection=conn,
        if_table_exists="append",
        engine="adbc",
    )


def _create_table_flows(conn: sqlite3.Connection) -> None:
    """Create main db table for capture flows from NFStream"""
    sql: str = read_sql_file("create_table_flows.sql")
    _ = conn.execute(sql)


def init_db() -> None:
    """Initializes the database if it doesn't exist yet."""
    if not DB_PATH.exists():
        logger.info(f"Initializing database at {DB_PATH}")
        # WAL is persistent (lives in the DB file), so set it once.
        with sqlite3.connect(str(DB_PATH), autocommit=True) as conn:
            _ = conn.execute("PRAGMA journal_mode = WAL")
            _create_table_flows(conn)
            conn.commit()
        logger.info(f"Database initialized at {DB_PATH}")
    else:
        logger.info(f"Databases found at {DB_PATH}")
