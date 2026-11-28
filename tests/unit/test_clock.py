from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from callboard.clock import FakeClock, SystemClock


def test_the_system_clock_answers_in_utc() -> None:
    assert SystemClock().now().tzinfo is UTC


def test_a_fake_clock_only_moves_when_told() -> None:
    clock = FakeClock(datetime(2026, 11, 14, 15, 0, tzinfo=UTC))
    first = clock.now()
    assert clock.now() == first
    clock.advance(timedelta(minutes=5))
    assert clock.now() - first == timedelta(minutes=5)


def test_a_fake_clock_normalises_to_utc() -> None:
    eastern = timezone(timedelta(hours=-5))
    clock = FakeClock(datetime(2026, 11, 14, 10, 0, tzinfo=eastern))
    assert clock.now() == datetime(2026, 11, 14, 15, 0, tzinfo=UTC)
    assert clock.now().tzinfo is UTC


def test_a_fake_clock_refuses_to_run_backwards() -> None:
    clock = FakeClock(datetime(2026, 11, 14, 15, 0, tzinfo=UTC))
    with pytest.raises(ValueError):
        clock.advance(timedelta(seconds=-1))
    with pytest.raises(ValueError):
        clock.set(datetime(2026, 11, 14, 14, 0, tzinfo=UTC))


def test_a_fake_clock_refuses_a_naive_start() -> None:
    with pytest.raises(ValueError):
        FakeClock(datetime(2026, 11, 14, 15, 0))  # noqa: DTZ001
