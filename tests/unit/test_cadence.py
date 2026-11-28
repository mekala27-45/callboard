from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from callboard.domain.cadence import CadenceState, cadence_state

CLOSE = datetime(2026, 11, 15, 5, 0, tzinfo=UTC)  # midnight in New York
NOON = CLOSE - timedelta(hours=12)
NEXT_MORNING = CLOSE + timedelta(hours=9)
MINUTE = timedelta(minutes=1)

# planned, published, now, data seen through, last attempt failed, expected
CASES = [
    # During the day.
    (2, 2, NOON, NOON - 5 * MINUTE, False, CadenceState.DONE),
    (2, 1, NOON, NOON - 5 * MINUTE, False, CadenceState.DUE),
    (2, 1, NOON, NOON - 31 * MINUTE, False, CadenceState.CANNOT_CONFIRM),
    (2, 1, NOON, NOON - 5 * MINUTE, True, CadenceState.CANNOT_CONFIRM),
    (2, 1, NOON, None, False, CadenceState.CANNOT_CONFIRM),
    # Enough posts seen is a fact, however old the data is.
    (2, 2, NOON, NOON - timedelta(hours=6), True, CadenceState.DONE),
    (2, 3, NEXT_MORNING, CLOSE - timedelta(hours=3), True, CadenceState.DONE),
    # After the day has closed.
    (2, 1, NEXT_MORNING, CLOSE, False, CadenceState.MISSED),
    (2, 1, NEXT_MORNING, CLOSE + timedelta(hours=1), True, CadenceState.MISSED),
    (2, 1, NEXT_MORNING, CLOSE - MINUTE, False, CadenceState.CANNOT_CONFIRM),
    (2, 0, NEXT_MORNING, None, False, CadenceState.CANNOT_CONFIRM),
    # Nothing planned means nothing owed.
    (0, 0, NEXT_MORNING, None, True, CadenceState.DONE),
]


@pytest.mark.parametrize(("planned", "published", "now", "through", "failing", "expected"), CASES)
def test_cadence_states(
    planned: int,
    published: int,
    now: datetime,
    through: datetime | None,
    failing: bool,
    expected: CadenceState,
) -> None:
    state = cadence_state(
        planned=planned,
        published=published,
        day_close=CLOSE,
        data_through=through,
        source_failing=failing,
        now=now,
    )
    assert state is expected


def test_a_stale_board_never_says_missed() -> None:
    # Whatever the counts, data that stops before the day closed cannot blame anyone.
    for published in range(3):
        for through in (None, CLOSE - MINUTE, CLOSE - timedelta(hours=20)):
            state = cadence_state(
                planned=3,
                published=published,
                day_close=CLOSE,
                data_through=through,
                source_failing=True,
                now=NEXT_MORNING,
            )
            assert state is CadenceState.CANNOT_CONFIRM
