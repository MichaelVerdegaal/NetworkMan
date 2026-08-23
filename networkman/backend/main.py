import asyncio
import http.client
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from loguru import logger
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
from networkman.capture.ingest import is_group_address
from networkman.config import MANUF_PATH
from networkman.db import SessionFactory, get_session, init_db
from networkman.db.models import Address, CaptureRun, Device, Flow
from networkman.db.queries import (
    query_get_device_activity,
    query_get_devices,
    query_get_flow_filter_options,
    query_get_flows,
)
from networkman.enrich.hostname import refresh_hostnames
from networkman.enrich.vendor import download_manuf, load_vendor_table, lookup_vendor

from .schemas import (
    CaptureRunSchema,
    CaptureStartRequest,
    DeviceActivitySchema,
    DeviceNameUpdate,
    DeviceSchema,
    FlowFilterOptionsSchema,
    FlowRowSchema,
    FlowSchema,
)

# How often device hostnames are looked up again.
HOSTNAME_REFRESH_SECONDS: int = 600


async def _refresh_hostnames_periodically() -> None:
    """Refresh device hostnames now and then every 10 minutes, until cancelled."""
    while True:
        try:
            await asyncio.to_thread(refresh_hostnames)
        except Exception:  # noqa: BLE001 - Keep refreshing after a failed round.
            logger.exception("Refreshing device hostnames failed")
        await asyncio.sleep(HOSTNAME_REFRESH_SECONDS)


async def _download_vendor_table() -> None:
    """Download the MAC vendor table when it is missing."""
    if MANUF_PATH.exists():
        return
    try:
        await asyncio.to_thread(download_manuf)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        logger.warning(f"MAC vendors unavailable, vendor table download failed: {exc}")
        return
    # Requests during the download cached an empty table.
    load_vendor_table.cache_clear()


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncGenerator[None]:
    """Initialize the database, device enrichment and the capture manager.

    Args:
        _application: FastAPI application entering its lifespan.

    Yields:
        None: Control while the application is running.
    """
    init_db()
    # In the background, so the backend does not wait on a slow download.
    vendor_task = asyncio.create_task(_download_vendor_table())
    capture_manager = CaptureManager()
    _application.state.capture = capture_manager
    capture_manager.interrupt_stale_runs()
    hostname_task = asyncio.create_task(_refresh_hostnames_periodically())
    try:
        yield
    finally:
        hostname_task.cancel()
        vendor_task.cancel()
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


@app.get("/flows/filters")
def get_flow_filter_options(
    session: Annotated[Session, Depends(get_session)],
) -> FlowFilterOptionsSchema:
    """Return the app categories and protocols the flows can be filtered on."""
    return FlowFilterOptionsSchema(**asdict(query_get_flow_filter_options(session)))


@app.get("/flows")
def get_flows(
    session: Annotated[Session, Depends(get_session)],
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    mac: str | None = None,
    category: Annotated[list[str] | None, Query()] = None,
    protocol: Annotated[list[str] | None, Query()] = None,
    ip_version: Annotated[list[int] | None, Query()] = None,
) -> dict[str, list[FlowRowSchema]]:
    """Return recent flows matching optional time bounds, a LAN device and filters.

    Args:
        session: Request-scoped database session.
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.
        mac: Optional device MAC; match flows involving one of its LAN IPs.
        category: App categories to keep, repeated per category. None keeps all.
        protocol: Protocols to keep, repeated per protocol. None keeps all.
        ip_version: IP versions to keep, repeated per version. None keeps both.

    Returns:
        A response dictionary containing flow records with their local and
        remote sides.

    Raises:
        HTTPException: If both bounds are set and start is not before end.
    """
    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status_code=422,
            detail="start must be earlier than end",
        )

    flow_records: list[tuple[Flow, str | None, str | None]] = query_get_flows(
        session,
        start,
        end,
        mac=mac,
        categories=category or (),
        protocols=protocol or (),
        ip_versions=ip_version or (),
    )
    device_macs = {
        device_mac
        for _, src_mac, dst_mac in flow_records
        for device_mac in (src_mac, dst_mac)
        if device_mac is not None
    }
    devices: dict[str, Device] = {
        device.mac_address: device
        for device in session.scalars(
            select(Device).where(Device.mac_address.in_(device_macs))
        ).all()
    }
    flow_ips = {ip for flow, _, _ in flow_records for ip in (flow.src_ip, flow.dst_ip)}
    address_scopes: dict[str, str] = dict(
        session.execute(
            select(Address.ip_address, Address.scope).where(
                Address.ip_address.in_(flow_ips)
            )
        )
        .tuples()
        .all()
    )

    flow_rows: list[FlowRowSchema] = []
    for flow, src_mac, dst_mac in flow_records:
        src_device = devices.get(src_mac) if src_mac is not None else None
        dst_device = devices.get(dst_mac) if dst_mac is not None else None
        if mac is not None:
            # The filtered device is the local side, also when both ends are LAN.
            local_is_src = src_mac == mac
        else:
            # NFStream's source sent the first packet it saw. A remote source
            # usually means the flow started before the capture did. A group
            # address is not a device, so it is never the local side.
            local_is_src = not (
                address_scopes.get(flow.src_ip) == "remote"
                and address_scopes.get(flow.dst_ip) == "lan"
                and not is_group_address(ip_address(flow.dst_ip))
            )
        local_device = src_device if local_is_src else dst_device
        remote_device = dst_device if local_is_src else src_device
        remote_mac = dst_mac if local_is_src else src_mac
        flow_rows.append(
            FlowRowSchema.model_validate(
                {
                    **FlowSchema.model_validate(flow).model_dump(),
                    "src_device_mac": src_mac,
                    "dst_device_mac": dst_mac,
                    "src_device_name": src_device and src_device.name,
                    "dst_device_name": dst_device and dst_device.name,
                    "src_device_hostname": src_device and src_device.hostname,
                    "dst_device_hostname": dst_device and dst_device.hostname,
                    "local_ip": flow.src_ip if local_is_src else flow.dst_ip,
                    "local_device_mac": src_mac if local_is_src else dst_mac,
                    "local_device_name": local_device and local_device.name,
                    "local_device_hostname": local_device and local_device.hostname,
                    "remote_ip": flow.dst_ip if local_is_src else flow.src_ip,
                    "remote_device_mac": remote_mac,
                    "remote_device_name": remote_device and remote_device.name,
                    "remote_device_hostname": remote_device and remote_device.hostname,
                }
            )
        )
    return {"flows": flow_rows}


def _device_schema(device: Device) -> DeviceSchema:
    """Validate a device and add the vendor of its MAC."""
    return DeviceSchema.model_validate(device).model_copy(
        update={"vendor": lookup_vendor(device.mac_address, load_vendor_table())}
    )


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
    return {"devices": [_device_schema(record) for record in device_records]}


@app.get("/devices/{mac}/activity")
def get_device_activity(
    mac: str,
    session: Annotated[Session, Depends(get_session)],
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
) -> DeviceActivitySchema:
    """Return a device with its top domains, apps and processes.

    Args:
        mac: Device MAC address.
        session: Request-scoped database session.
        start: Inclusive lower bound for the first-seen timestamp of flows.
        end: Exclusive upper bound for the first-seen timestamp of flows.

    Returns:
        The device and a summary of its flows.

    Raises:
        HTTPException: If both bounds are set and start is not before end, or if
            no device has the supplied MAC address.
    """
    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status_code=422,
            detail="start must be earlier than end",
        )
    device = session.get(Device, mac)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")

    activity = query_get_device_activity(session, mac, start, end)
    return DeviceActivitySchema(device=_device_schema(device), **asdict(activity))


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
    return _device_schema(device)
