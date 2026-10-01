from loguru import logger
from sqlalchemy import event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.pool import ConnectionPoolEntry
from sqlmodel import Session, create_engine

from networkman.config import DB_PATH

from .models import Flow

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(
    dbapi_connection: DBAPIConnection,
    _connection_record: ConnectionPoolEntry,
) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout = 5000")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute("PRAGMA foreign_keys = ON")
    finally:
        cursor.close()


def get_session() -> Session:
    """Create a SQLModel session."""
    return Session(engine)


SessionFactory = get_session


def init_db() -> None:
    """Create database tables and enable SQLite write-ahead logging."""
    logger.info(f"Initializing database at {DB_PATH}")
    with engine.connect() as connection:
        _ = connection.exec_driver_sql("PRAGMA journal_mode = WAL")
        connection.commit()
    Flow.metadata.create_all(engine)
