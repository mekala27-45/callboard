"""The vocabulary of the agency. Every enum here is also a CHECK constraint in the schema."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPS_MANAGER = "ops_manager"
    ACCOUNT_MANAGER = "account_manager"
    OPERATOR = "operator"
    FINANCE = "finance"


class Platform(StrEnum):
    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"
    X = "x"
    SNAPCHAT = "snapchat"
    YOUTUBE = "youtube"


class IntegrationKind(StrEnum):
    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"
    X = "x"
    SNAPCHAT = "snapchat"
    YOUTUBE = "youtube"
    SUBSCRIPTIONS = "subscriptions"
    LINKS = "links"


SOCIAL_KINDS: tuple[IntegrationKind, ...] = tuple(IntegrationKind(p.value) for p in Platform)


class IntegrationState(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    NEEDS_RECONNECT = "needs_reconnect"
    PAUSED = "paused"


class PostFormat(StrEnum):
    REEL = "reel"
    STORY = "story"
    VIDEO = "video"
    POST = "post"
    SPOTLIGHT = "spotlight"
    PUBLIC_STORY = "public_story"
    SHORT = "short"


# Posts per day by format. A primary account carries the full plan, a second account a lighter one.
PRIMARY_PLAN: dict[Platform, dict[PostFormat, int]] = {
    Platform.INSTAGRAM: {PostFormat.REEL: 2, PostFormat.STORY: 3},
    Platform.TIKTOK: {PostFormat.VIDEO: 3},
    Platform.X: {PostFormat.POST: 5},
    Platform.SNAPCHAT: {PostFormat.SPOTLIGHT: 2, PostFormat.STORY: 10, PostFormat.PUBLIC_STORY: 1},
    Platform.YOUTUBE: {PostFormat.SHORT: 2},
}
SECOND_PLAN: dict[Platform, dict[PostFormat, int]] = {
    Platform.INSTAGRAM: {PostFormat.REEL: 1, PostFormat.STORY: 2},
    Platform.TIKTOK: {PostFormat.VIDEO: 2},
    Platform.X: {PostFormat.POST: 3},
    Platform.SNAPCHAT: {PostFormat.SPOTLIGHT: 1, PostFormat.STORY: 5, PostFormat.PUBLIC_STORY: 1},
    Platform.YOUTUBE: {PostFormat.SHORT: 1},
}


class RevenueType(StrEnum):
    NEW_SUBSCRIPTION = "new_subscription"
    RENEWAL = "renewal"
    TIP = "tip"
    PAID_MESSAGE = "paid_message"
    PAID_POST = "paid_post"
    REFUND = "refund"
    CHARGEBACK = "chargeback"


class Status(StrEnum):
    """The four things a figure can say about itself."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    STALE = "stale"
    MISMATCH = "mismatch"


class FigureKind(StrEnum):
    REVENUE = "revenue"
    CLICKS = "clicks"
    SOCIAL = "social"


SOCIAL_METRICS: tuple[str, ...] = ("followers", "views", "likes")


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    DEAD = "dead"


class RunStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    DEFERRED = "deferred"


class AlertState(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class BreakState(StrEnum):
    OPEN = "open"
    REPAIR_REQUESTED = "repair_requested"
    FAILED = "failed"
    CLOSED = "closed"


class CreatorStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"


class AccessState(StrEnum):
    OK = "ok"
    NEEDS_RECONNECT = "needs_reconnect"
    LOCKED_OUT = "locked_out"


class HealthState(StrEnum):
    OK = "ok"
    WARNING = "warning"
    RESTRICTED = "restricted"
    BANNED = "banned"


def sql_list(values: type[StrEnum] | tuple[str, ...]) -> str:
    """'a', 'b', 'c' for use inside a CHECK constraint."""
    items = [v.value if isinstance(v, StrEnum) else v for v in values]
    return ", ".join(f"'{item}'" for item in items)


_PROPER = {"youtube": "YouTube", "tiktok": "TikTok", "x": "X"}


def proper(term: str) -> str:
    """A vendor or platform name the way people write it: youtube becomes YouTube."""
    return _PROPER.get(term, term.replace("_", " ").capitalize())
