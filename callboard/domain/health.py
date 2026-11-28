"""Account health incidents: what can go wrong with an account, and how one moves to an end.

A warning, a restriction or a ban comes from the platform. An access failure or a security
event is ours: we cannot get in, or someone else did. Each incident has one owner and a date
for the next follow up while it is active, so none is opened and forgotten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from callboard.domain.terms import AccessState, HealthState


class IncidentKind(StrEnum):
    WARNING = "warning"
    RESTRICTION = "restriction"
    BAN = "ban"
    ACCESS_FAILURE = "access_failure"
    SECURITY = "security"


class IncidentState(StrEnum):
    OPEN = "open"
    APPEAL_SENT = "appeal_sent"
    WAITING_ON_PLATFORM = "waiting_on_platform"
    WAITING_ON_CREATOR = "waiting_on_creator"
    RECOVERED = "recovered"
    REPLACED = "replaced"
    CLOSED = "closed"


S = IncidentState
ACTIVE = frozenset({S.OPEN, S.APPEAL_SENT, S.WAITING_ON_PLATFORM, S.WAITING_ON_CREATOR})
ENDED = frozenset(S) - ACTIVE

# Where an incident may go from each state. An active incident may wait on anyone or end.
# A recovered account can have the same trouble again, so recovered may reopen. Replaced and
# closed are final: new trouble on a replaced account is a new incident.
MOVES: dict[IncidentState, frozenset[IncidentState]] = {
    S.OPEN: frozenset(S) - {S.OPEN},
    S.APPEAL_SENT: frozenset(S) - {S.APPEAL_SENT, S.OPEN},
    S.WAITING_ON_PLATFORM: frozenset(S) - {S.WAITING_ON_PLATFORM, S.OPEN},
    S.WAITING_ON_CREATOR: frozenset(S) - {S.WAITING_ON_CREATOR, S.OPEN},
    S.RECOVERED: frozenset({S.OPEN, S.CLOSED}),
    S.REPLACED: frozenset(),
    S.CLOSED: frozenset(),
}

MIN_WORDS = 10  # characters, for a summary or a note that has to say something
FOLLOW_UP_WITHIN = timedelta(days=30)


@dataclass(frozen=True)
class Move:
    """What a person asks for when they move an incident."""

    to: IncidentState
    note: str
    platform_reference: str | None = None
    follow_up_due: date | None = None


def follow_up_problem(due: date | None, today: date) -> str | None:
    """Why a follow up date is not acceptable for an active incident, or None."""
    if due is None:
        return "An active incident needs a date for the next follow up."
    if due < today:
        return "The follow up date is in the past."
    if due > today + FOLLOW_UP_WITHIN:
        return "Follow up within 30 days. An incident nobody looks at for a month is forgotten."
    return None


def problems(
    current: IncidentState, known_reference: str | None, move: Move, today: date
) -> dict[str, str]:
    """Field by field, what is wrong with a move. Empty when it may go ahead."""
    found: dict[str, str] = {}
    if move.to not in MOVES[current]:
        allowed = ", ".join(sorted(state.value.replace("_", " ") for state in MOVES[current]))
        found["to"] = (
            f"An incident that is {current.value.replace('_', ' ')} cannot move there. "
            + (f"It can move to: {allowed}." if allowed else "It is final.")
        )
        return found
    if len(move.note.strip()) < MIN_WORDS:
        found["note"] = "Say what happened, in a sentence."
    if move.to is S.APPEAL_SENT and not (move.platform_reference or known_reference or "").strip():
        found["platform_reference"] = "An appeal has a case number from the platform. Enter it."
    if move.to in ACTIVE:
        problem = follow_up_problem(move.follow_up_due, today)
        if problem:
            found["follow_up_due"] = problem
    return found


# What an incident does to the account while it is active. A replaced account did not
# recover, so it keeps the mark of what ended it.
_HEALTH = {
    IncidentKind.WARNING: HealthState.WARNING,
    IncidentKind.RESTRICTION: HealthState.RESTRICTED,
    IncidentKind.BAN: HealthState.BANNED,
}
_HEALTH_ORDER = [HealthState.OK, HealthState.WARNING, HealthState.RESTRICTED, HealthState.BANNED]
_LOCKS = frozenset({IncidentKind.ACCESS_FAILURE, IncidentKind.SECURITY})


def counts_against_account(state: IncidentState) -> bool:
    return state in ACTIVE or state is S.REPLACED


def account_states(
    incidents: list[tuple[IncidentKind, IncidentState]],
) -> tuple[HealthState, AccessState]:
    """The health and access state an account should show, given all of its incidents."""
    health = HealthState.OK
    access = AccessState.OK
    for kind, state in incidents:
        if not counts_against_account(state):
            continue
        implied = _HEALTH.get(kind, HealthState.OK)
        if _HEALTH_ORDER.index(implied) > _HEALTH_ORDER.index(health):
            health = implied
        if kind in _LOCKS:
            access = AccessState.LOCKED_OUT
    return health, access
