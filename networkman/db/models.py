from datetime import UTC, datetime
from typing import final, override

from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import DateTime, TypeDecorator


@final
class UTCDateTime(TypeDecorator[datetime]):
    """Store aware datetimes as naive UTC and return them as aware UTC."""

    impl = DateTime
    cache_ok = True

    @override
    def process_bind_param(
        self,
        value: datetime | None,
        dialect: Dialect,
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("UTCDateTime requires a timezone-aware datetime.")
        return value.astimezone(UTC).replace(tzinfo=None)

    @override
    def process_result_value(
        self,
        value: datetime | None,
        dialect: Dialect,
    ) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    """Declarative base for database models."""


class FlowRecord(Base):
    """Database record for a captured network flow."""

    __tablename__: str = "flows"

    src_ip: Mapped[str] = mapped_column(primary_key=True)
    src_port: Mapped[int] = mapped_column(primary_key=True)
    src_mac: Mapped[str] = mapped_column()
    dst_ip: Mapped[str] = mapped_column(primary_key=True)
    dst_port: Mapped[int] = mapped_column(primary_key=True)
    dst_mac: Mapped[str] = mapped_column()
    protocol: Mapped[str] = mapped_column()
    bidirectional_first_seen: Mapped[datetime] = mapped_column(
        UTCDateTime(), primary_key=True
    )
    bidirectional_last_seen: Mapped[datetime] = mapped_column(
        UTCDateTime(), primary_key=True
    )
