from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from networkman.config import DISPLAY_TIMEZONE
from networkman.db import FlowRecord, get_session, init_db


class Flow(BaseModel):
    """API representation of a captured network flow."""

    src_ip: str
    src_port: int
    src_mac: str
    dst_ip: str
    dst_port: int
    dst_mac: str
    protocol: str
    bidirectional_first_seen: datetime
    bidirectional_last_seen: datetime


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncGenerator[None]:
    """Initialize the database at application startup."""
    init_db()
    yield


app = FastAPI(lifespan=lifespan)


def _utc_day_bounds(day: date) -> tuple[datetime, datetime]:
    """Return the UTC bounds for a local calendar day."""
    start_of_day = datetime.combine(day, time.min, tzinfo=DISPLAY_TIMEZONE)
    start_of_next_day = datetime.combine(
        day + timedelta(days=1),
        time.min,
        tzinfo=DISPLAY_TIMEZONE,
    )
    return (
        start_of_day.astimezone(UTC),
        start_of_next_day.astimezone(UTC),
    )


@app.get("/flows")
def get_flows(
    session: Annotated[Session, Depends(get_session)],
    first_seen_date: date | None = None,
    last_seen_date: date | None = None,
) -> dict[str, list[Flow]]:
    """Return up to 100 flows matching optional local calendar-day filters."""
    query = (
        select(
            FlowRecord.src_ip,
            FlowRecord.src_port,
            FlowRecord.src_mac,
            FlowRecord.dst_ip,
            FlowRecord.dst_port,
            FlowRecord.dst_mac,
            FlowRecord.protocol,
            FlowRecord.bidirectional_first_seen,
            FlowRecord.bidirectional_last_seen,
        )
        .order_by(FlowRecord.bidirectional_first_seen.desc())
        .limit(100)
    )

    if first_seen_date is not None:
        start_utc, end_utc = _utc_day_bounds(first_seen_date)
        query = query.where(FlowRecord.bidirectional_first_seen >= start_utc)
        query = query.where(FlowRecord.bidirectional_first_seen < end_utc)
    if last_seen_date is not None:
        start_utc, end_utc = _utc_day_bounds(last_seen_date)
        query = query.where(FlowRecord.bidirectional_last_seen >= start_utc)
        query = query.where(FlowRecord.bidirectional_last_seen < end_utc)

    flow_mappings = session.execute(query).mappings()
    return {"flows": [Flow.model_validate(row) for row in flow_mappings]}
