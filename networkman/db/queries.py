from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import Select, and_, select

from networkman.config import DISPLAY_TIMEZONE

from .models import Flow


def _utc_day_bounds(day: date) -> tuple[datetime, datetime]:
    """Convert a local calendar day into a half-open UTC interval.

    Args:
        day: Calendar date in the configured display timezone.

    Returns:
        A pair containing the inclusive UTC start and exclusive UTC end.
    """
    start_of_day = datetime.combine(day, time.min, tzinfo=DISPLAY_TIMEZONE)
    start_of_next_day = datetime.combine(
        day + timedelta(days=1),
        time.min,
        tzinfo=DISPLAY_TIMEZONE,
    )
    return start_of_day.astimezone(UTC), start_of_next_day.astimezone(UTC)


def query_get_flows(
    first_seen_date: date | None = None,
    last_seen_date: date | None = None,
) -> Select[tuple[Flow]]:
    """Build the ordered, limited query for flows matching optional dates.

    Args:
        first_seen_date: Optional local date to filter the first-seen timestamp.
        last_seen_date: Optional local date to filter the last-seen timestamp.

    Returns:
        A select statement ordered by descending first-seen time and limited to
        100 records. Each supplied date adds an inclusive-start, exclusive-end
        UTC range condition.
    """
    query = select(Flow).order_by(Flow.bidirectional_first_seen.desc()).limit(100)

    if first_seen_date is not None:
        start_utc, end_utc = _utc_day_bounds(first_seen_date)
        query = query.where(
            and_(
                Flow.bidirectional_first_seen >= start_utc,
                Flow.bidirectional_first_seen < end_utc,
            )
        )
    if last_seen_date is not None:
        start_utc, end_utc = _utc_day_bounds(last_seen_date)
        query = query.where(
            and_(
                Flow.bidirectional_last_seen >= start_utc,
                Flow.bidirectional_last_seen < end_utc,
            )
        )

    return query
