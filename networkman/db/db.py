import sqlite3
from pathlib import Path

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


def insert_query(conn: sqlite3.Connection, sql_file: str, **sql_params: object) -> None:
    """Helper function around an INSERT statement type SQL query"""
    sql: str = read_sql_file(sql_file)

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


def read_sql_file(filename: str) -> str:
    """Read the contents of a SQL file from the queries directory."""
    if not QUERIES_PATH.exists():
        raise FileNotFoundError(f"Query file {filename} not found.")
    filepath: Path = QUERIES_PATH / filename
    with open(filepath) as f:
        return f.read()


def init_db() -> None:
    """Initializes the database if it doesn't exist yet."""
    if not DB_PATH.exists():
        logger.info(f"Initializing database at {DB_PATH}")
        # WAL is persistent (lives in the DB file), so set it once.
        with sqlite3.connect(str(DB_PATH), autocommit=True) as conn:
            _ = conn.execute("PRAGMA journal_mode = WAL")
            _ = conn.execute(read_sql_file("create_table_flows.sql"))
            conn.commit()
        logger.info(f"Database initialized at {DB_PATH}")
    else:
        logger.info(f"Databases found at {DB_PATH}")
