from collections.abc import Generator

from sqlalchemy import URL, create_engine, event, inspect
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
    """Set connection-local SQLite PRAGMAs for a newly opened connection.

    Args:
        dbapi_connection: Newly opened SQLite DB-API connection.
        _connection_record: SQLAlchemy pool record associated with the connection.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA busy_timeout = 5000")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute("PRAGMA foreign_keys = ON")
    finally:
        cursor.close()


def init_db() -> None:
    """Create mapped tables and indexes that do not already exist.

    ``create_all`` creates an index only together with its table, so indexes added
    to an existing table are created one by one.
    """
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        device_columns = {
            column["name"] for column in inspect(connection).get_columns("devices")
        }
        if "name" not in device_columns:
            connection.exec_driver_sql(
                "ALTER TABLE devices ADD COLUMN name VARCHAR(80)"
            )
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(engine, checkfirst=True)


def get_session() -> Generator[Session]:
    """Provide a database session and close it after the request.

    Yields:
        Session: Open SQLAlchemy session bound to the application engine.
    """
    with SessionFactory() as session:
        yield session
