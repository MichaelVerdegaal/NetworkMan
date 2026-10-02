from datetime import datetime

from sqlalchemy import Select, select

from .models import Flow


def query_get_flows(
    start: datetime | None = None,
    end: datetime | None = None,
) -> Select[tuple[Flow]]:
    """Build the ordered, limited query for flows in an optional UTC range.

    Args:
        start: Inclusive lower bound for the first-seen timestamp.
        end: Exclusive upper bound for the first-seen timestamp.

    Returns:
        A select statement ordered by descending first-seen time and limited to
        100 records. Each supplied bound adds one condition on
        ``bidirectional_first_seen``.
    """
    query = select(Flow).order_by(Flow.bidirectional_first_seen.desc()).limit(100)

    if start is not None:
        query = query.where(Flow.bidirectional_first_seen >= start)
    if end is not None:
        query = query.where(Flow.bidirectional_first_seen < end)

    return query
