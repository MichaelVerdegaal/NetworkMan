from collections.abc import Generator

from sqlalchemy import URL, case, create_engine, event, func, inspect, or_, update
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import InstrumentedAttribute, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from networkman.config import DB_PATH

from .models import Base, Flow

engine: Engine = create_engine(
    URL.create("sqlite", database=DB_PATH.as_posix()),
    connect_args={"check_same_thread": False},
)
SessionFactory: sessionmaker[Session] = sessionmaker(bind=engine)

# SQLite's user_version: the last one-off data migration in init_db that has run.
DATA_VERSION: int = 2

# Flow columns where older captures stored NFStream's "" instead of NULL.
NULLABLE_TEXT_FLOW_COLUMNS: tuple[InstrumentedAttribute[str | None], ...] = (
    Flow.application_name,
    Flow.application_category_name,
    Flow.requested_server_name,
    Flow.client_fingerprint,
    Flow.server_fingerprint,
    Flow.user_agent,
    Flow.content_type,
    Flow.system_process_name,
)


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
    """Create missing tables, columns and indexes, then run pending data migrations.

    ``create_all`` creates an index only together with its table, so indexes added
    to an existing table are created one by one. Data migrations run once per
    database; SQLite's ``user_version`` records the last one that ran.
    """
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        device_columns = {
            column["name"] for column in inspect(connection).get_columns("devices")
        }
        # Columns added to devices after the table was first created.
        for column_name, column_type in (
            ("name", "VARCHAR(80)"),
            ("hostname", "VARCHAR(253)"),
        ):
            if column_name not in device_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE devices ADD COLUMN {column_name} {column_type}"
                )
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(engine, checkfirst=True)

    with engine.begin() as connection:
        data_version: int = connection.exec_driver_sql(
            "PRAGMA user_version"
        ).scalar_one()
        if data_version < 1:
            # Store "not seen" as NULL, as ingest does now.
            connection.execute(
                update(Flow)
                .where(
                    or_(
                        *(column == "" for column in NULLABLE_TEXT_FLOW_COLUMNS),
                        Flow.system_process_pid < 0,
                    )
                )
                .values(
                    {
                        **{
                            column: func.nullif(column, "")
                            for column in NULLABLE_TEXT_FLOW_COLUMNS
                        },
                        Flow.system_process_pid: case(
                            (Flow.system_process_pid < 0, None),
                            else_=Flow.system_process_pid,
                        ),
                    }
                )
            )
        if data_version < 2:
            # Older captures stored this confidence name with a typo.
            connection.execute(
                update(Flow)
                .where(Flow.application_confidence == "DEEP_PACKET_NSPECTION")
                .values(application_confidence="DEEP_PACKET_INSPECTION")
            )
        if data_version < DATA_VERSION:
            connection.exec_driver_sql(f"PRAGMA user_version = {DATA_VERSION}")


def get_session() -> Generator[Session]:
    """Provide a database session and close it after the request.

    Yields:
        Session: Open SQLAlchemy session bound to the application engine.
    """
    with SessionFactory() as session:
        yield session
