from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class FlowSchema(BaseModel):
    """Pydantic Schema for the Flow model"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    capture_run_id: int
    nfstream_id: int
    recorded_at: datetime
    src_ip: str
    src_port: int
    src_mac: str
    dst_ip: str
    dst_port: int
    dst_mac: str
    protocol: str
    first_seen: datetime
    last_seen: datetime
    ip_version: int
    bidirectional_duration_ms: int
    bidirectional_packets: int
    bidirectional_bytes: int
    src2dst_packets: int
    src2dst_bytes: int
    dst2src_packets: int
    dst2src_bytes: int
    application_name: str | None = None
    application_category_name: str | None = None
    application_is_guessed: bool
    application_confidence: str
    requested_server_name: str | None = None
    client_fingerprint: str | None = None
    server_fingerprint: str | None = None
    user_agent: str | None = None
    content_type: str | None = None
    system_process_name: str | None = None
    system_process_pid: int | None = None


class FlowRowSchema(FlowSchema):
    """A flow for the Flows table, with its endpoints resolved to LAN devices.

    The local side is the LAN endpoint, or the device the flows are filtered on,
    and the remote side the other one. When both endpoints are on the LAN, the
    local side is the source.
    """

    src_device_mac: str | None = None
    dst_device_mac: str | None = None
    src_device_name: str | None = None
    dst_device_name: str | None = None
    src_device_hostname: str | None = None
    dst_device_hostname: str | None = None
    local_ip: str
    local_device_mac: str | None = None
    local_device_name: str | None = None
    local_device_hostname: str | None = None
    remote_ip: str
    remote_device_mac: str | None = None
    remote_device_name: str | None = None
    remote_device_hostname: str | None = None


class FlowFilterOptionsSchema(BaseModel):
    """The app categories and protocols that occur in the flows, sorted by name."""

    categories: list[str]
    protocols: list[str]


class CaptureRunSchema(BaseModel):
    """Public capture-run details, excluding process and streamer settings."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    interface: str
    status: str
    error: str | None = None
    started_at: datetime
    stopped_at: datetime | None = None
    flow_count: int


class CaptureStartRequest(BaseModel):
    """Request body for starting a capture on a network interface."""

    interface: str


class DeviceSchema(BaseModel):
    """Pydantic Schema for the Device model"""

    model_config = ConfigDict(from_attributes=True)

    mac_address: str
    name: str | None = None
    hostname: str | None = None
    # Registered maker of the MAC prefix, or "Randomised MAC".
    vendor: str | None = None
    ipv4_addresses: list[str]
    ipv6_addresses: list[str]
    first_seen: datetime
    last_seen: datetime


class TopEntrySchema(BaseModel):
    """A domain, app or process, with the flows and bytes it accounts for."""

    name: str | None
    # Only set for apps: nDPI's category of the app.
    category: str | None = None
    flow_count: int
    total_bytes: int


class DeviceActivitySchema(BaseModel):
    """A device, with a summary of its flows in a time range."""

    device: DeviceSchema
    flow_count: int
    total_bytes: int
    first_seen: datetime | None
    last_seen: datetime | None
    top_domains: list[TopEntrySchema]
    top_apps: list[TopEntrySchema]
    top_processes: list[TopEntrySchema]


class DeviceNameUpdate(BaseModel):
    """Validated payload for setting or clearing a device name."""

    name: str | None = Field(max_length=80)
