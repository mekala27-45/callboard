"""Day boundaries and schedules. Times are stored in UTC. Days follow the agency time zone."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from callboard.settings import AGENCY_TZ


def local_day(at: datetime, tz: str = AGENCY_TZ) -> date:
    return at.astimezone(ZoneInfo(tz)).date()


def day_start(day: date, tz: str = AGENCY_TZ) -> datetime:
    return datetime.combine(day, time(0), tzinfo=ZoneInfo(tz)).astimezone(UTC)


def day_close(day: date, tz: str = AGENCY_TZ) -> datetime:
    """The first instant that is no longer part of the day. A day is 23, 24 or 25 hours long."""
    return day_start(day + timedelta(days=1), tz)


def day_range(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def closed_days(now: datetime, count: int, tz: str = AGENCY_TZ) -> list[date]:
    """The last `count` local days that have ended, oldest first."""
    today = local_day(now, tz)
    return [today - timedelta(days=n) for n in range(count, 0, -1)]


def _field(spec: str, low: int, high: int) -> frozenset[int]:
    values: set[int] = set()
    for part in spec.split(","):
        base, _, step_text = part.partition("/")
        step = int(step_text) if step_text else 1
        if step < 1:
            raise ValueError(f"Bad step in cron field: {spec}")
        if base == "*":
            start, end = low, high
        elif "-" in base:
            a, b = base.split("-", 1)
            start, end = int(a), int(b)
        else:
            start = int(base)
            end = high if step_text else start
        if start < low or end > high or start > end:
            raise ValueError(f"Cron field out of range: {spec}")
        values.update(range(start, end + 1, step))
    return frozenset(values)


def _candidates(
    day: date, hour: int, minute: int, zone: ZoneInfo, both_folds: bool
) -> list[datetime]:
    naive = datetime(day.year, day.month, day.day, hour, minute)  # noqa: DTZ001
    first = naive.replace(tzinfo=zone)
    if first.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != naive:
        return []  # the clocks jumped over this minute in spring
    found = [first.astimezone(UTC)]
    second = naive.replace(tzinfo=zone, fold=1)
    if both_folds and second.utcoffset() != first.utcoffset():
        found.append(second.astimezone(UTC))  # the repeated hour in autumn
    return found


def cron_next(expr: str, after: datetime, tz: str = AGENCY_TZ) -> datetime:
    """The first time strictly after `after` that matches a five field cron line in `tz`.

    A job with a fixed hour runs once on the night the clocks go back. A job with a wildcard
    hour keeps its interval through the repeated hour.
    """
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(f"A cron line has five fields: {expr}")
    minutes = _field(parts[0], 0, 59)
    hours = _field(parts[1], 0, 23)
    days_of_month = _field(parts[2], 1, 31)
    months = _field(parts[3], 1, 12)
    weekdays = frozenset(v % 7 for v in _field(parts[4], 0, 7))
    dom_any, dow_any = parts[2] == "*", parts[4] == "*"
    both_folds = parts[1].startswith("*")

    zone = ZoneInfo(tz)
    day = after.astimezone(zone).date()
    for _ in range(366 * 5):
        dom_ok = day.day in days_of_month
        dow_ok = (day.weekday() + 1) % 7 in weekdays
        day_ok = (dom_ok and dow_ok) if (dom_any or dow_any) else (dom_ok or dow_ok)
        if day.month in months and day_ok:
            found: list[datetime] = []
            for hour in sorted(hours):
                for minute in sorted(minutes):
                    found.extend(_candidates(day, hour, minute, zone, both_folds))
            later = sorted(c for c in found if c > after)
            if later:
                return later[0]
        day += timedelta(days=1)
    raise ValueError(f"Cron line never matches: {expr}")
