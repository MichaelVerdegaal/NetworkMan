import ipaddress
from datetime import UTC, datetime
from typing import final, override

from sqlalchemy import CheckConstraint, ForeignKey, Index, String
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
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
        """Convert an aware datetime to naive UTC for storage.

        Args:
            value: Datetime value to bind, or ``None``.
            dialect: SQLAlchemy dialect handling the bind operation.

        Returns:
            The value converted to naive UTC, or ``None``.

        Raises:
            ValueError: If a non-null value has no timezone information.
        """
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
        """Mark a stored naive UTC datetime as timezone-aware UTC.

        Args:
            value: Datetime value read from the database, or ``None``.
            dialect: SQLAlchemy dialect that produced the value.

        Returns:
            The value with UTC timezone information, or ``None``.
        """
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    """Declarative base for database models."""


@final
class Device(Base):
    """A physical network interface on the LAN, identified by its MAC."""

    __tablename__: str = "devices"

    mac_address: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str | None] = mapped_column(String(80))
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    addresses: Mapped[list[DeviceAddress]] = relationship(
        order_by="DeviceAddress.last_seen.desc()"
    )

    @property
    def ipv4_addresses(self) -> list[str]:
        """IPv4 LAN addresses this device held, most recently seen first."""
        return [
            address.ip_address
            for address in self.addresses
            if ipaddress.ip_address(address.ip_address).version == 4
        ]

    @property
    def ipv6_addresses(self) -> list[str]:
        """IPv6 LAN addresses this device held, most recently seen first."""
        return [
            address.ip_address
            for address in self.addresses
            if ipaddress.ip_address(address.ip_address).version == 6
        ]


@final
class Address(Base):
    """An IP address seen in a flow, on the LAN or remote."""

    __tablename__: str = "addresses"
    __table_args__: tuple[CheckConstraint, ...] = (
        CheckConstraint("ip_version IN (4, 6)"),
        CheckConstraint("scope IN ('lan', 'remote')"),
    )

    ip_address: Mapped[str] = mapped_column(primary_key=True)
    ip_version: Mapped[int] = mapped_column()
    scope: Mapped[str] = mapped_column()


@final
class DeviceAddress(Base):
    """Which device held which LAN address, and when."""

    __tablename__: str = "device_addresses"
    # Flow queries look up the owner of an IP at a point in time.
    __table_args__: tuple[Index, ...] = (
        Index("ix_device_addresses_ip_time", "ip_address", "first_seen", "last_seen"),
    )

    mac_address: Mapped[str] = mapped_column(
        ForeignKey("devices.mac_address"), primary_key=True
    )
    ip_address: Mapped[str] = mapped_column(
        ForeignKey("addresses.ip_address"), primary_key=True
    )
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime())
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime())


@final
class Flow(Base):
    """Database record for a captured network flow."""

    __tablename__: str = "flows"

    src_ip: Mapped[str] = mapped_column(
        ForeignKey("addresses.ip_address"), primary_key=True
    )
    src_port: Mapped[int] = mapped_column(primary_key=True)
    # Raw observation: the MAC names a device only when the IP is on the LAN.
    src_mac: Mapped[str] = mapped_column()
    dst_ip: Mapped[str] = mapped_column(
        ForeignKey("addresses.ip_address"), primary_key=True
    )
    dst_port: Mapped[int] = mapped_column(primary_key=True)
    dst_mac: Mapped[str] = mapped_column()
    protocol: Mapped[str] = mapped_column()
    first_seen: Mapped[datetime] = mapped_column(
        UTCDateTime(), primary_key=True, index=True
    )
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), primary_key=True)
