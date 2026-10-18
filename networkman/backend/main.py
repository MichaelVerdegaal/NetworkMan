import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import AwareDatetime
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from networkman.backend.capture import (
    CAPTURE_AVAILABLE,
    CaptureManager,
    CaptureStatus,
    InterfaceInfo,
    get_interfaces,
)
from networkman.db import SessionFactory, get_session, init_db
from networkman.db.models import CaptureRun, Device, Flow
from networkman.db.queries import query_get_devices, query_get_flows

from .schemas import (
    CaptureRunSchema,
    CaptureStartRequest,
    DeviceNameUpdate,
    DeviceSchema,
    FlowSchema,
)


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncGenerator[None]:
    """Initialize database resources for the application lifespan.

    Args:
        _application: FastAPI application entering its lifespan.

    Yields:
        None: Control while the application is running.
    """
    init_db()
    capture_manager = CaptureManager()
    _application.state.capture = capture_manager
    capture_manager.interrupt_stale_runs()
    try:
        yield
    finally:
        await capture_manager.stop()


app = FastAPI(lifespan=lifespan)


@app.get("/interfaces")
def list_interfaces() -> dict[str, list[InterfaceInfo]]:
    """Return configured network interfaces and their IP addresses."""
    return {"interfaces": get_interfaces()}


@app.get("/capture/status")
async def get_capture_status(request: Request) -> CaptureStatus:
    """Return the current worker state and most recent capture run."""
    capture_manager: CaptureManager = request.app.state.capture
    return await capture_manager.status()


@app.post("/capture/start")
async def start_capture(
    capture_request: CaptureStartRequest,
    request: Request,
) -> CaptureStatus:
    """Start capturing on a configured interface."""
    capture_manager: CaptureManager = request.app.state.capture
    return await capture_manager.start(capture_request.interface)


@app.post("/capture/stop")
async def stop_capture(request: Request) -> CaptureStatus:
    """Stop the active capture, if one exists."""
    capture_manager: CaptureManager = request.app.state.capture
    return await capture_manager.stop()


def _get_initial_flow_id() -> int:
    """Return the ID just before the 20 most recent flows."""
    with SessionFactory() as session:
        latest_id = session.scalar(select(func.max(Flow.id)))
    return (latest_id or 0) - 20


def _read_capture_events(
    last_id: int,
    capture_manager: CaptureManager,
) -> tuple[list[FlowSchema], CaptureStatus]:
    """Read one flow batch and current run status for an SSE client."""
    with SessionFactory() as session:
        flows = session.scalars(
            select(Flow).where(Flow.id > last_id).order_by(Flow.id.asc()).limit(100)
        ).all()
        flow_schemas = [FlowSchema.model_validate(flow) for flow in flows]
        capture_run = session.scalar(
            select(CaptureRun).order_by(CaptureRun.id.desc()).limit(1)
        )
        status: CaptureStatus = {
            "available": CAPTURE_AVAILABLE,
            "running": capture_manager.is_running(),
            "run": (
                CaptureRunSchema.model_validate(capture_run)
                if capture_run is not None
                else None
            ),
        }
    return flow_schemas, status


async def _capture_event_stream(
    last_id: int,
    capture_manager: CaptureManager,
) -> AsyncGenerator[ServerSentEvent]:
    """Yield flow events and status changes while the client stays connected."""
    previous_status: tuple[bool, int | None, str | None, int | None] | None = None
    while True:
        flows, status = await asyncio.to_thread(
            _read_capture_events,
            last_id,
            capture_manager,
        )
        run = status["run"]
        # The flow count is part of the key so the status line's count stays live.
        status_key = (
            status["running"],
            run.id if run is not None else None,
            run.status if run is not None else None,
            run.flow_count if run is not None else None,
        )
        if status_key != previous_status:
            yield ServerSentEvent(event="status", data=status)
            previous_status = status_key

        for flow in flows:
            last_id = flow.id
            yield ServerSentEvent(event="flow", id=str(flow.id), data=flow)

        await asyncio.sleep(1)


@app.get("/capture/events", response_class=EventSourceResponse)
async def capture_events(request: Request) -> AsyncGenerator[ServerSentEvent]:
    """Stream recent flows and capture status changes over server-sent events."""
    last_event_id = request.headers.get("Last-Event-ID") or request.query_params.get(
        "lastEventId"
    )
    if last_event_id:
        try:
            last_id = int(last_event_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Last-Event-ID must be an integer",
            ) from exc
    else:
        last_id = await asyncio.to_thread(_get_initial_flow_id)

    capture_manager: CaptureManager = request.app.state.capture
    async for event in _capture_event_stream(last_id, capture_manager):
        yield event


@app.get("/flows/activity")
def get_flows_activity(
    session: Annotated[Session, Depends(get_session)],
    minutes: Annotated[int, Query(gt=0)] = 60,
) -> dict[str, datetime | list[int] | int]:
    """Return recorded flow counts per minute, including the current minute."""
    end: datetime = datetime.now(UTC).replace(second=0, microsecond=0)
    start: datetime = end - timedelta(minutes=minutes - 1)
    end_exclusive: datetime = end + timedelta(minutes=1)
    minute_bucket = func.strftime("%Y-%m-%d %H:%M", Flow.recorded_at).label("minute")
    activity = (
        select(minute_bucket, func.count(Flow.id).label("flow_count"))
        .where(Flow.recorded_at >= start, Flow.recorded_at < end_exclusive)
        .group_by(minute_bucket)
        .cte("activity")
    )
    latest_flow = select(func.coalesce(func.max(Flow.id), 0).label("last_id")).cte(
        "latest_flow"
    )
    rows = session.execute(
        select(
            activity.c.minute, activity.c.flow_count, latest_flow.c.last_id
        ).select_from(latest_flow.outerjoin(activity, true()))
    ).all()

    counts: list[int] = [0] * minutes
    last_id: int = int(rows[0].last_id) if rows else 0
    for bucket, count, _ in rows:
        if bucket is None:
            continue
        bucket_start = datetime.strptime(bucket, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
        index = int((bucket_start - start).total_seconds() // 60)
        if 0 <= index < minutes:
            counts[index] = int(count)

    return {"end": end, "counts": counts, "last_id": last_id}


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
