from datetime import datetime

from pydantic import BaseModel, ConfigDict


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
    bidirectional_first_seen: datetime
    bidirectional_last_seen: datetime
