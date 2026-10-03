from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Flow


def query_get_flows(
    session: Session,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 100,
) -> list[Flow]:
    """Query Flows table

    Ordered by Flows first-seen timestamp in descending order. Limited to 100 records
    by default.

    Args:
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.
        limit: Maximum number of records to return.

    Returns:
        A list of Flow records
    """
    query = select(Flow).order_by(Flow.first_seen.desc()).limit(limit)

    # Filter date-range
    if start is not None:
        query = query.where(Flow.first_seen >= start)
    if end is not None:
        query = query.where(Flow.first_seen < end)

    flow_records = session.scalars(query).all()
    return flow_records
