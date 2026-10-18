from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from networkman.db import get_session, init_db
from networkman.db.models import Device, Flow
from networkman.db.queries import query_get_devices, query_get_flows

from .schemas import DeviceNameUpdate, DeviceSchema, FlowSchema


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncGenerator[None]:
    """Initialize database resources for the application lifespan.

    Args:
        _application: FastAPI application entering its lifespan.

    Yields:
        None: Control while the application is running.
    """
    init_db()
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/flows")
def get_flows(
    session: Annotated[Session, Depends(get_session)],
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    mac: str | None = None,
) -> dict[str, list[FlowSchema]]:
    """Return recent flows matching optional time bounds and a LAN device.

    Args:
        session: Request-scoped database session.
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.
        mac: Optional device MAC; match flows involving one of its LAN IPs.

    Returns:
        A response dictionary containing validated flow records.

    Raises:
        HTTPException: If both bounds are set and start is not before end.
    """
    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status_code=422,
            detail="start must be earlier than end",
        )

    flow_records: list[tuple[Flow, str | None, str | None]] = query_get_flows(
        session, start, end, mac=mac
    )
    device_macs = {
        device_mac
        for _, src_mac, dst_mac in flow_records
        for device_mac in (src_mac, dst_mac)
        if device_mac is not None
    }
    device_names = {
        device.mac_address: device.name
        for device in session.scalars(
            select(Device).where(Device.mac_address.in_(device_macs))
        ).all()
    }
    return {
        "flows": [
            FlowSchema.model_validate(flow).model_copy(
                update={
                    "src_device_mac": src_mac,
                    "dst_device_mac": dst_mac,
                    "src_device_name": (
                        device_names.get(src_mac) if src_mac is not None else None
                    ),
                    "dst_device_name": (
                        device_names.get(dst_mac) if dst_mac is not None else None
                    ),
                }
            )
            for flow, src_mac, dst_mac in flow_records
        ]
    }


@app.get("/devices")
def get_devices(
    session: Annotated[Session, Depends(get_session)],
    mac: str | None = None,
) -> dict[str, list[DeviceSchema]]:
    """Return LAN devices with the addresses they held.

    Args:
        session: Request-scoped database session.
        mac: Optional device MAC to return as the only device.

    Returns:
        A response dictionary containing validated device records.
    """
    device_records: list[Device] = query_get_devices(session, mac=mac)
    return {
        "devices": [DeviceSchema.model_validate(record) for record in device_records]
    }


@app.patch("/devices/{mac}/name")
def update_device_name(
    mac: str,
    name_update: DeviceNameUpdate,
    session: Annotated[Session, Depends(get_session)],
) -> DeviceSchema:
    """Set or clear a device's display name.

    Args:
        mac: Device MAC address.
        name_update: New name, or ``None`` to clear the name.
        session: Request-scoped database session.

    Returns:
        The updated device.

    Raises:
        HTTPException: If no device has the supplied MAC address.
    """
    device = session.get(Device, mac)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")

    normalized_name = name_update.name.strip() if name_update.name is not None else ""
    device.name = normalized_name or None
    session.commit()
    session.refresh(device)
    return DeviceSchema.model_validate(device)
