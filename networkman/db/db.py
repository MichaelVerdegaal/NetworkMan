from collections.abc import Generator

from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from networkman.config import DB_PATH

from .models import Base

engine: Engine = create_engine(
    URL.create("sqlite", database=DB_PATH.as_posix()),
    connect_args={"check_same_thread": False},
)
SessionFactory: sessionmaker[Session] = sessionmaker(bind=engine)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(
    dbapi_connection: DBAPIConnection,
    _connection_record: ConnectionPoolEntry,
) -> None:
    """Set SQLite PRAGMAs for each newly opened connection."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA busy_timeout = 5000")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute("PRAGMA foreign_keys = ON")
    finally:
        cursor.close()


def init_db() -> None:
    """Create database tables from the ORM metadata when absent."""
    Base.metadata.create_all(engine)


def get_session() -> Generator[Session]:
    """Yield a session for one FastAPI request."""
    with SessionFactory() as session:
        yield session
