"""Did the posts go out? Done, due, missed, or we cannot confirm."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

# Posts are pulled every ten minutes. Three missed pulls and today's list can no longer be trusted.
FRESH_FOR = timedelta(minutes=30)


class CadenceState(StrEnum):
    DONE = "done"
    DUE = "due"
    MISSED = "missed"
    CANNOT_CONFIRM = "cannot_confirm"


def cadence_state(
    *,
    planned: int,
    published: int,
    day_close: datetime,
    data_through: datetime | None,
    source_failing: bool,
    now: datetime,
    fresh_for: timedelta = FRESH_FOR,
) -> CadenceState:
    """The state of one account, format and local day.

    `data_through` is the vendor time up to which we have seen every post of the account.
    `source_failing` is true when the last attempt to reach the platform failed.

    A post we have seen is a fact, so enough posts means done however old the data is. The
    other direction needs care: missed puts a person's name next to a failure, so it is said
    only when the data covers the whole day. Stale data never blames a person.
    """
    if published >= planned:
        return CadenceState.DONE
    if now < day_close:
        fresh = data_through is not None and not source_failing and now - data_through <= fresh_for
        return CadenceState.DUE if fresh else CadenceState.CANNOT_CONFIRM
    if data_through is not None and data_through >= day_close:
        return CadenceState.MISSED
    return CadenceState.CANNOT_CONFIRM
