"""The words and the pure rules of triage: what may be proposed, and when a fact stands.

A triage note is written about one alert. It may come from a model or from the rules. Either
way a fact stands only when every value it quotes is the value that is stored, and an action
is only ever one of six.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class ActionKind(StrEnum):
    RETRY_JOB = "retry_job"
    REPLAY_DEAD_LETTERS = "replay_dead_letters"
    REQUEST_REDELIVERY = "request_redelivery"
    PAUSE_INTEGRATION = "pause_integration"
    ASK_OWNER_TO_RECONNECT = "ask_owner_to_reconnect"
    NO_ACTION = "no_action"


class ActionState(StrEnum):
    NONE = "none"  # nothing to approve: no action was proposed, or the proposal was refused
    PROPOSED = "proposed"
    APPROVED = "approved"  # a person said yes and the worker has it
    DONE = "done"
    FAILED = "failed"
    DECLINED = "declined"


class WrittenBy(StrEnum):
    MODEL = "model"
    RULES = "rules"


class NoteStatus(StrEnum):
    READY = "ready"
    NEEDS_REVIEW = "needs_review"


class Outcome(StrEnum):
    CLEARED = "cleared"
    NOT_CLEARED = "not_cleared"


class Decision(StrEnum):
    APPROVED = "approved"
    DECLINED = "declined"


# What each action is aimed at, as the kind of an evidence reference.
TARGET_KIND: dict[ActionKind, str | None] = {
    ActionKind.RETRY_JOB: "job",
    ActionKind.REPLAY_DEAD_LETTERS: "dead_letters",
    ActionKind.REQUEST_REDELIVERY: "break",
    ActionKind.PAUSE_INTEGRATION: "integration",
    ActionKind.ASK_OWNER_TO_RECONNECT: "integration",
    ActionKind.NO_ACTION: None,
}

ACTION_WORDS: dict[ActionKind, str] = {
    ActionKind.RETRY_JOB: "Retry the job",
    ActionKind.REPLAY_DEAD_LETTERS: "Replay the dead letters",
    ActionKind.REQUEST_REDELIVERY: "Ask the vendor to send the events again",
    ActionKind.PAUSE_INTEGRATION: "Pause the integration",
    ActionKind.ASK_OWNER_TO_RECONNECT: "Ask the owner to reconnect",
    ActionKind.NO_ACTION: "No action",
}

# kind:key.field, as in integration:youtube.state or job:41.attempts. The key may hold dots.
REFERENCE = re.compile(r"^(?P<kind>[a-z_]+):(?P<key>[A-Za-z0-9_.-]+?)\.(?P<field>[a-z_]+)$")
TARGET = re.compile(r"^(?P<kind>[a-z_]+):(?P<key>[A-Za-z0-9_.-]+)$")
NUMBER = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Quote:
    ref: str
    value: str


@dataclass(frozen=True)
class Fact:
    text: str
    evidence: tuple[Quote, ...]


def same(stored: str, quoted: str) -> bool:
    return stored.strip().lower() == quoted.strip().lower()


def judge(fact: Fact, stored: Callable[[str], str | None]) -> str | None:
    """Why this fact does not stand, or None when it does.

    `stored` gives the value behind a reference as it is now, or None when nothing is there.
    A number in the sentence has to come from a value the fact cites. That is the rule that
    stops a right reference from carrying a wrong number.
    """
    if not fact.evidence:
        return "It cites no evidence."
    known: set[str] = set()
    for quote in fact.evidence:
        if not REFERENCE.match(quote.ref):
            return "It cites something that is not a reference."
        value = stored(quote.ref)
        if value is None:
            return "It cites a reference that does not resolve."
        if not same(value, quote.value):
            return "It quotes a value that is not the stored one."
        known.update(NUMBER.findall(value))
        known.update(NUMBER.findall(quote.ref))
    for number in NUMBER.findall(fact.text):
        if number not in known:
            return "It states a number that none of its evidence holds."
    return None


def action_problem(kind: str, target: str | None) -> str | None:
    """Why a proposed action is refused, or None. Only the six kinds, each with its target."""
    if kind not in set(ActionKind):
        return "The action is not one of the six that may be proposed."
    wanted = TARGET_KIND[ActionKind(kind)]
    if wanted is None:
        return None
    match = TARGET.match(target or "")
    if match is None or match.group("kind") != wanted:
        return f"This action needs a target of the kind {wanted}."
    return None
