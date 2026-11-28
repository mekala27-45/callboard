"""The schema guard. Every upstream payload must match one of these shapes exactly.

Strict means no coercion and no extra fields. A vendor that renames a field or turns a number
into a string does not get half understood: the whole batch is set aside and a person is told.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from callboard.domain.terms import PostFormat, RevenueType


class UnknownShape(Exception):
    """The payload is not in a shape we know. Carries what arrived, for the dead letter."""

    def __init__(self, what: str, problem: str, raw: Any) -> None:
        super().__init__(f"{what}: {problem}")
        self.what = what
        self.problem = problem
        self.raw = raw


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class RevenueEventIn(Shape):
    id: str = Field(min_length=1)
    type: RevenueType
    creator: str
    gross_cents: int
    currency: Literal["USD"]
    fan: str
    occurred_at: datetime


class SubscriptionDelivery(Shape):
    delivery_id: str
    kind: Literal["live", "redelivery"]
    sent_at: datetime
    events: list[RevenueEventIn] = Field(min_length=1, max_length=500)


class ClickEventIn(Shape):
    id: str = Field(min_length=1)
    link: str
    occurred_at: datetime


class LinkDelivery(Shape):
    delivery_id: str
    kind: Literal["live", "redelivery", "replay"]
    sent_at: datetime
    events: list[ClickEventIn] = Field(min_length=1, max_length=500)


class MetricsRow(Shape):
    day: date
    followers: int
    views: int
    likes: int


class MetricsPage(Shape):
    data: list[MetricsRow]
    next_cursor: str | None
    tz: str
    as_of: datetime


class PostRow(Shape):
    id: str = Field(min_length=1)
    format: PostFormat
    published_at: datetime


class PostsPage(Shape):
    data: list[PostRow]
    cursor: str
    has_more: bool
    as_of: datetime


class SummaryRow(Shape):
    link: str
    clicks: int = Field(ge=0)


class SummaryPage(Shape):
    data: list[SummaryRow]
    next_cursor: str | None
    day: date
    tz: str
    as_of: datetime


class TokenGrant(Shape):
    access_token: str = Field(min_length=16)
    token_type: Literal["bearer"]
    expires_in: int = Field(gt=0)


class RedeliveryAccepted(Shape):
    accepted: int
    unknown: list[str]


class ReplayAccepted(Shape):
    accepted: int


def guard[S: Shape](shape: type[S], payload: Any, what: str) -> S:
    """Validate parsed JSON against a shape, or raise UnknownShape with a short reason."""
    try:
        # Validating from JSON text keeps strict mode honest about types while still reading
        # dates and times from their ISO form.
        return shape.model_validate_json(json.dumps(payload))
    except (ValidationError, TypeError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            problem = f"{where}: {first['msg']}"
        else:
            problem = "not valid JSON"
        raise UnknownShape(what, problem[:300], payload) from exc
