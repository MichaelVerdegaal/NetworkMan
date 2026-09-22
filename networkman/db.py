import sqlite3

from networkman.config import DB_PATH


def get_connection() -> sqlite3.Connection:
    """Get a new database connection with proper PRAGMA settings."""
    conn = sqlite3.connect(str(DB_PATH), autocommit=True)
    # Set outside a transaction, then switch to PEP 249 control.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.autocommit = False
    return conn


def create_table_flows(conn: sqlite3.Connection) -> None:
    """Create main db table for capture flows from NFStream"""
    _ = conn.execute(
        """
        CREATE TABLE flows (
            src_ip TEXT,
            src_port TEXT,
            src_mac TEXT,
            dst_ip TEXT,
            dst_port TEXT,
            dst_mac TEXT,
            protocol TEXT,
            bidirectional_first_seen TEXT,
            bidirectional_last_seen TEXT,
            PRIMARY KEY (bidirectional_first_seen, bidirectional_last_seen, src_ip, src_port, dst_ip, dst_port)
        )
        """
    )


def init_db() -> None:
    """Initializes the database if it doesn't exist yet."""
    if not DB_PATH.exists():
        # WAL is persistent (lives in the DB file), so set it once.
        with sqlite3.connect(str(DB_PATH), autocommit=True) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            create_table_flows(conn)
            conn.commit()
