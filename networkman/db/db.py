import sqlite3
from pathlib import Path
from typing import Any

from loguru import logger

from networkman.config import DB_PATH, QUERIES_PATH


def get_connection() -> sqlite3.Connection:
    """Get a new database connection with proper PRAGMA settings."""
    conn = sqlite3.connect(str(DB_PATH), autocommit=True)
    # Set outside a transaction, then switch autocommit to off
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.autocommit = False
    return conn


def _read_sql_file(filename: str) -> str:
    """Read the contents of a SQL file from the queries directory."""
    if not QUERIES_PATH.exists():
        raise FileNotFoundError(f"Query file {filename} not found.")
    filepath: Path = QUERIES_PATH / filename
    with open(filepath) as f:
        return f.read()


def insert_query(conn: sqlite3.Connection, sql_file: str, **sql_params) -> None:
    """Helper function around an INSERT statement type SQL query"""
    sql: str = _read_sql_file(sql_file)

    # Start a transaction
    cursor = conn.cursor()
    try:
        # Execute multiple insert queries
        cursor.execute(sql, sql_params)
        # Commit the changes
        conn.commit()
    except sqlite3.Error as e:
        # Rollback the transaction if any error occurs
        conn.rollback()
        logger.error(f"An error occurred: {e}")
    finally:
        cursor.close()


def select_query(conn: sqlite3.Connection, sql_file: str, **sql_params) -> list[Any]:
    """Helper function around a SELECT statement type SQL query"""
    sql: str = _read_sql_file(sql_file)
    cursor = conn.cursor()
    try:
        cursor.execute(sql, sql_params)
        return cursor.fetchall()
    finally:
        cursor.close()


def _create_table_flows(conn: sqlite3.Connection) -> None:
    """Create main db table for capture flows from NFStream"""
    sql: str = _read_sql_file("create_table_flows.sql")
    _ = conn.execute(sql)


def init_db() -> None:
    """Initializes the database if it doesn't exist yet."""
    if not DB_PATH.exists():
        logger.info(f"Initializing database at {DB_PATH}")
        # WAL is persistent (lives in the DB file), so set it once.
        with sqlite3.connect(str(DB_PATH), autocommit=True) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            _create_table_flows(conn)
            conn.commit()
        logger.info(f"Database initialized at {DB_PATH}")
    else:
        logger.info(f"Databases found at {DB_PATH}")
