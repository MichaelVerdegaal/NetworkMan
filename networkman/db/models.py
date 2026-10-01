from typing import ClassVar

from pydantic import AwareDatetime
from sqlmodel import Field, SQLModel


class Flow(SQLModel, table=True):
    __tablename__: ClassVar[str] = "flows"  # pyright: ignore[reportIncompatibleVariableOverride]

    src_ip: str = Field(primary_key=True, description="Source IP address")
    src_port: int = Field(primary_key=True, description="Source port number")
    src_mac: str = Field(description="Source MAC address")
    dst_ip: str = Field(primary_key=True, description="Destination IP address")
    dst_port: int = Field(primary_key=True, description="Destination port number")
    dst_mac: str = Field(description="Destination MAC address")
    protocol: str = Field(description="Protocol used")
    bidirectional_first_seen: AwareDatetime = Field(
        primary_key=True, description="Datetime of first packet in flow"
    )
    bidirectional_last_seen: AwareDatetime = Field(
        primary_key=True, description="Datetime of last packet in flow"
    )
