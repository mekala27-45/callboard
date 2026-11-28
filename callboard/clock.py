from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """The current time, always timezone aware and in UTC."""
        ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FakeClock:
    """Tests and the property harness move this by hand. Nothing else may sleep or read the wall."""

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("FakeClock needs a timezone aware start.")
        self._now = start.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        if delta < timedelta(0):
            raise ValueError("The clock does not run backwards.")
        self._now += delta

    def set(self, at: datetime) -> None:
        at = at.astimezone(UTC)
        if at < self._now:
            raise ValueError("The clock does not run backwards.")
        self._now = at
