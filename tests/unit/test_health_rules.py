"""The rules for account incidents and for coverage, as tables."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from callboard.domain.coverage import cover
from callboard.domain.health import (
    ACTIVE,
    ENDED,
    MOVES,
    IncidentKind,
    IncidentState,
    Move,
    account_states,
    problems,
)
from callboard.domain.terms import AccessState, HealthState

TODAY = date(2026, 11, 28)
SOON = TODAY + timedelta(days=3)
S = IncidentState
K = IncidentKind
NOTE = "The platform answered the appeal."


def test_every_state_is_either_active_or_ended_and_final_states_go_nowhere() -> None:
    assert set(S) == ACTIVE | ENDED and not ACTIVE & ENDED
    assert MOVES[S.CLOSED] == frozenset() and MOVES[S.REPLACED] == frozenset()
    assert MOVES[S.RECOVERED] == {S.OPEN, S.CLOSED}  # the same trouble can come back
    for state in ACTIVE:
        assert MOVES[state] >= ENDED, f"{state} can always end"
        assert state not in MOVES[state]


@pytest.mark.parametrize(
    ("current", "move", "wrong"),
    [
        (S.OPEN, Move(S.WAITING_ON_PLATFORM, NOTE, follow_up_due=SOON), set()),
        (S.OPEN, Move(S.RECOVERED, NOTE), set()),  # an ended incident needs no follow up
        (S.OPEN, Move(S.WAITING_ON_CREATOR, NOTE), {"follow_up_due"}),
        (S.OPEN, Move(S.WAITING_ON_CREATOR, NOTE, follow_up_due=TODAY - timedelta(days=1)),
         {"follow_up_due"}),
        (S.OPEN, Move(S.WAITING_ON_CREATOR, NOTE, follow_up_due=TODAY + timedelta(days=31)),
         {"follow_up_due"}),
        (S.OPEN, Move(S.APPEAL_SENT, NOTE, follow_up_due=SOON), {"platform_reference"}),
        (S.OPEN, Move(S.APPEAL_SENT, NOTE, "CASE-4411", SOON), set()),
        (S.OPEN, Move(S.RECOVERED, "ok"), {"note"}),
        (S.CLOSED, Move(S.OPEN, NOTE, follow_up_due=SOON), {"to"}),
        (S.REPLACED, Move(S.CLOSED, NOTE), {"to"}),
        (S.APPEAL_SENT, Move(S.OPEN, NOTE, follow_up_due=SOON), {"to"}),
        (S.RECOVERED, Move(S.OPEN, NOTE, follow_up_due=SOON), set()),
    ],
)  # fmt: skip
def test_a_move_is_refused_field_by_field(
    current: IncidentState, move: Move, wrong: set[str]
) -> None:
    assert set(problems(current, None, move, TODAY)) == wrong


def test_an_appeal_may_reuse_the_case_number_the_incident_already_has() -> None:
    again = Move(S.APPEAL_SENT, NOTE, follow_up_due=SOON)
    assert problems(S.WAITING_ON_CREATOR, "CASE-4411", again, TODAY) == {}


def test_a_refused_move_says_where_the_incident_can_go() -> None:
    message = problems(S.RECOVERED, None, Move(S.REPLACED, NOTE), TODAY)["to"]
    assert (
        message == "An incident that is recovered cannot move there. It can move to: closed, open."
    )
    final = problems(S.CLOSED, None, Move(S.OPEN, NOTE), TODAY)["to"]
    assert final.endswith("It is final.")


@pytest.mark.parametrize(
    ("incidents", "health", "access"),
    [
        ([], HealthState.OK, AccessState.OK),
        ([(K.WARNING, S.OPEN)], HealthState.WARNING, AccessState.OK),
        ([(K.WARNING, S.OPEN), (K.BAN, S.APPEAL_SENT)], HealthState.BANNED, AccessState.OK),
        ([(K.RESTRICTION, S.RECOVERED)], HealthState.OK, AccessState.OK),
        ([(K.BAN, S.CLOSED)], HealthState.OK, AccessState.OK),
        ([(K.BAN, S.REPLACED)], HealthState.BANNED, AccessState.OK),  # it did not recover
        ([(K.ACCESS_FAILURE, S.WAITING_ON_CREATOR)], HealthState.OK, AccessState.LOCKED_OUT),
        ([(K.SECURITY, S.OPEN), (K.WARNING, S.OPEN)], HealthState.WARNING, AccessState.LOCKED_OUT),
        ([(K.SECURITY, S.RECOVERED)], HealthState.OK, AccessState.OK),
    ],
)
def test_the_account_shows_the_worst_of_what_is_still_against_it(
    incidents: list[tuple[IncidentKind, IncidentState]],
    health: HealthState,
    access: AccessState,
) -> None:
    assert account_states(incidents) == (health, access)


@pytest.mark.parametrize(
    ("primary_out", "backup_id", "backup_out", "covered", "by"),
    [
        (False, 2, False, True, 1),
        (False, None, False, True, 1),
        (False, 2, True, True, 1),
        (True, 2, False, True, 2),
        (True, None, False, False, None),
        (True, 2, True, False, None),
    ],
)
def test_an_account_is_covered_when_its_primary_or_its_backup_is_in(
    primary_out: bool, backup_id: int | None, backup_out: bool, covered: bool, by: int | None
) -> None:
    found = cover(primary_id=1, primary_out=primary_out, backup_id=backup_id, backup_out=backup_out)
    assert (found.covered, found.by) == (covered, by)
    assert found.reason
