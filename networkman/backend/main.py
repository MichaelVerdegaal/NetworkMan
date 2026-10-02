from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from networkman.db import get_session, init_db
from networkman.db.queries import query_get_flows

from .schemas import FlowSchema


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
    first_seen_date: date | None = None,
    last_seen_date: date | None = None,
) -> dict[str, list[FlowSchema]]:
    """Return up to 100 recent flows matching optional local-day filters.

    Args:
        session: Request-scoped database session.
        first_seen_date: Local calendar day for the first-seen timestamp.
        last_seen_date: Local calendar day for the last-seen timestamp.

    Returns:
        A response dictionary containing validated flow records.
    """
    query = query_get_flows(first_seen_date, last_seen_date)

    flow_records = session.scalars(query)
    return {"flows": [FlowSchema.model_validate(record) for record in flow_records]}
