from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class FlowSchema(BaseModel):
    """Pydantic Schema for the Flow model"""

    model_config = ConfigDict(from_attributes=True)

    src_ip: str
    src_port: int
    src_mac: str
    dst_ip: str
    dst_port: int
    dst_mac: str
    protocol: str
    first_seen: datetime
    last_seen: datetime
    src_device_mac: str | None = None
    dst_device_mac: str | None = None
    src_device_name: str | None = None
    dst_device_name: str | None = None


class DeviceSchema(BaseModel):
    """Pydantic Schema for the Device model"""

    model_config = ConfigDict(from_attributes=True)

    mac_address: str
    name: str | None = None
    ipv4_addresses: list[str]
    ipv6_addresses: list[str]
    first_seen: datetime
    last_seen: datetime


class DeviceNameUpdate(BaseModel):
    """Validated payload for setting or clearing a device name."""

    name: str | None = Field(max_length=80)
