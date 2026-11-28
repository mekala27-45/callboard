from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from callboard.domain.days import cron_next, day_close, day_range, day_start, local_day

NY = ZoneInfo("America/New_York")
SPRING_FORWARD = date(2026, 3, 8)
FALL_BACK = date(2026, 11, 1)


def ny(year: int, month: int, day: int, hour: int, minute: int = 0, *, fold: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY, fold=fold).astimezone(UTC)


def test_an_evening_event_in_new_york_belongs_to_the_local_day() -> None:
    # 23:30 in New York is already tomorrow in UTC.
    assert local_day(ny(2026, 11, 14, 23, 30)) == date(2026, 11, 14)
    assert local_day(ny(2026, 11, 15, 0, 0)) == date(2026, 11, 15)


@pytest.mark.parametrize(
    ("day", "hours"),
    [(date(2026, 11, 14), 24), (SPRING_FORWARD, 23), (FALL_BACK, 25)],
)
def test_a_day_is_as_long_as_the_clock_change_makes_it(day: date, hours: int) -> None:
    assert day_close(day) - day_start(day) == timedelta(hours=hours)


def test_days_meet_with_no_gap_and_no_overlap_across_both_clock_changes() -> None:
    for day in day_range(date(2026, 3, 6), date(2026, 3, 10)) + day_range(
        date(2026, 10, 30), date(2026, 11, 3)
    ):
        assert day_close(day) == day_start(day + timedelta(days=1))
        assert local_day(day_start(day)) == day
        assert local_day(day_close(day) - timedelta(microseconds=1)) == day


def test_every_minute_schedule_moves_one_minute() -> None:
    after = ny(2026, 11, 14, 10, 0)
    assert cron_next("* * * * *", after) == after + timedelta(minutes=1)


def test_a_daily_schedule_waits_for_tomorrow_once_today_has_passed() -> None:
    assert cron_next("15 6 * * *", ny(2026, 11, 14, 5, 0)) == ny(2026, 11, 14, 6, 15)
    assert cron_next("15 6 * * *", ny(2026, 11, 14, 6, 15)) == ny(2026, 11, 15, 6, 15)


def test_a_stepped_range_keeps_its_offset() -> None:
    after = ny(2026, 11, 14, 10, 3)
    assert cron_next("2-59/10 * * * *", after) == ny(2026, 11, 14, 10, 12)


def test_a_time_the_clocks_skip_in_spring_runs_the_next_day() -> None:
    # 02:30 does not exist on the day the clocks go forward.
    assert cron_next("30 2 * * *", ny(2026, 3, 8, 0, 0)) == ny(2026, 3, 9, 2, 30)


def test_a_fixed_hour_job_runs_once_on_the_night_the_clocks_go_back() -> None:
    first = cron_next("30 1 * * *", ny(2026, 11, 1, 0, 0))
    assert first == ny(2026, 11, 1, 1, 30, fold=0)
    assert cron_next("30 1 * * *", first) == ny(2026, 11, 2, 1, 30)


def test_an_interval_job_keeps_its_interval_through_the_repeated_hour() -> None:
    at = ny(2026, 11, 1, 0, 50)
    seen = []
    for _ in range(14):
        at = cron_next("*/10 * * * *", at)
        seen.append(at)
    gaps = {b - a for a, b in itertools.pairwise(seen)}
    assert gaps == {timedelta(minutes=10)}
    assert seen[-1] - seen[0] == timedelta(minutes=130)


def test_weekday_and_day_of_month_follow_cron_rules() -> None:
    # 14 November 2026 is a Saturday. Day 6 is Saturday, day 0 and 7 are Sunday.
    saturday = ny(2026, 11, 14, 0, 0) - timedelta(minutes=1)
    assert cron_next("0 9 * * 6", saturday) == ny(2026, 11, 14, 9, 0)
    assert cron_next("0 9 * * 0", saturday) == ny(2026, 11, 15, 9, 0)
    assert cron_next("0 9 * * 7", saturday) == ny(2026, 11, 15, 9, 0)
    assert cron_next("0 9 1 * *", saturday) == ny(2026, 12, 1, 9, 0)
    # With both set, either one is enough.
    assert cron_next("0 9 20 * 0", saturday) == ny(2026, 11, 15, 9, 0)


@pytest.mark.parametrize(
    "line", ["* * * *", "61 * * * *", "*/0 * * * *", "5-2 * * * *", "a * * * *"]
)
def test_a_bad_cron_line_is_refused(line: str) -> None:
    with pytest.raises(ValueError):
        cron_next(line, ny(2026, 11, 14, 10, 0))
