from __future__ import annotations

import hashlib
import itertools
from datetime import date, timedelta

import pytest

from callboard.domain.sanity import social_problem
from callboard.ingest.payloads import MetricsPage, SubscriptionDelivery, UnknownShape, guard
from callboard.ingest.statement import COLUMNS, StatementCorrupt, parse_statement
from callboard.queue.jobs import BACKOFF_CAP, backoff

DAY = date(2026, 11, 13)
TZ = "America/New_York"
HEADER = (
    "# statement day=2026-11-13 timezone=America/New_York "
    "period_start=2026-11-13T05:00:00Z period_end=2026-11-14T05:00:00Z currency=USD"
)
LINES = [
    "ev_1,cr_001,tip,2000,400,1600,2026-11-13T15:04:05Z",
    "ev_2,cr_001,refund,-999,-200,-799,2026-11-13T16:00:00Z",
]


def statement(lines: list[str] = LINES, *, rows: int | None = None, columns: str = COLUMNS) -> str:
    digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    count = len(lines) if rows is None else rows
    return "\n".join([HEADER, columns, *lines, f"# rows={count} sha256={digest}", ""])


def test_a_whole_statement_is_read() -> None:
    parsed = parse_statement(statement(), expected_day=DAY, expected_tz=TZ)
    assert [line.event_id for line in parsed.lines] == ["ev_1", "ev_2"]
    assert parsed.lines[1].gross_cents == -999 and parsed.lines[1].net_cents == -799
    assert parsed.period_end - parsed.period_start == timedelta(hours=24)


def test_a_statement_cut_off_before_its_trailer_is_refused() -> None:
    cut = "\n".join(statement().split("\n")[:3])
    with pytest.raises(StatementCorrupt):
        parse_statement(cut, expected_day=DAY, expected_tz=TZ)


def test_a_statement_with_a_lost_line_is_refused() -> None:
    whole = statement().split("\n")
    del whole[2]
    with pytest.raises(StatementCorrupt, match="2 rows and the file has 1"):
        parse_statement("\n".join(whole), expected_day=DAY, expected_tz=TZ)


def test_a_statement_with_an_altered_amount_is_refused() -> None:
    altered = statement().replace("2000,400,1600", "9000,1800,7200")
    with pytest.raises(StatementCorrupt):
        parse_statement(altered, expected_day=DAY, expected_tz=TZ)


@pytest.mark.parametrize(
    "body",
    [
        statement(columns="event_id,creator,type,amount,fee,net,occurred_at"),
        statement(["ev_1,cr_001,tip,20.00,4.00,16.00,2026-11-13T15:04:05Z"]),
        statement(["ev_1,cr_001,gift,2000,400,1600,2026-11-13T15:04:05Z"]),
        statement(["ev_1,cr_001,tip,2000,400,1500,2026-11-13T15:04:05Z"]),
        statement().replace("day=2026-11-13", "day=2026-11-12"),
        "not a statement",
    ],
)
def test_a_statement_in_another_shape_is_an_unknown_shape(body: str) -> None:
    with pytest.raises(UnknownShape):
        parse_statement(body, expected_day=DAY, expected_tz=TZ)


EVENT = {
    "id": "ev_1",
    "type": "tip",
    "creator": "cr_001",
    "gross_cents": 2000,
    "currency": "USD",
    "fan": "fan_1",
    "occurred_at": "2026-11-13T15:04:05Z",
}


def delivery(**changes: object) -> dict[str, object]:
    return {
        "delivery_id": "dl_1",
        "kind": "live",
        "sent_at": "2026-11-13T15:04:07Z",
        "events": [{**EVENT, **changes}],
    }


def test_a_known_delivery_passes_the_guard() -> None:
    parsed = guard(SubscriptionDelivery, delivery(), "subscription delivery")
    assert parsed.events[0].gross_cents == 2000


@pytest.mark.parametrize(
    "changes",
    [
        {"gross_cents": "2000"},  # a number that became a string
        {"gross_cents": 20.0},  # a number that became a decimal
        {"type": "gift"},  # a type we do not know
        {"currency": "EUR"},
        {"extra": True},  # a field we did not agree on
        {"occurred_at": "yesterday"},
    ],
)
def test_the_guard_refuses_anything_it_does_not_know(changes: dict[str, object]) -> None:
    with pytest.raises(UnknownShape):
        guard(SubscriptionDelivery, delivery(**changes), "subscription delivery")


def test_the_guard_refuses_a_renamed_field_and_names_it() -> None:
    renamed = {key: value for key, value in EVENT.items() if key != "gross_cents"}
    body = {**delivery(), "events": [{**renamed, "amount": "20.00"}]}
    with pytest.raises(UnknownShape) as caught:
        guard(SubscriptionDelivery, body, "subscription delivery")
    assert "gross_cents" in caught.value.problem


def test_the_guard_refuses_a_page_that_is_not_an_object() -> None:
    with pytest.raises(UnknownShape):
        guard(MetricsPage, ["not", "a", "page"], "metrics")


@pytest.mark.parametrize(
    ("followers", "views", "likes", "previous", "problem"),
    [
        (10_000, 500, 20, 9_900, None),
        (10_000, 500, 20, None, None),
        (-1, 500, 20, 9_900, "Followers came back negative"),
        (10_000, -5, 20, 9_900, "Views came back negative"),
        (0, 0, 0, 12_000, "Followers went from 12,000 to 0"),
        (40_000, 500, 20, 12_000, "Followers went from 12,000 to 40,000"),
        (900, 10, 1, 300, None),  # small accounts swing too easily to judge
    ],
)
def test_a_snapshot_is_checked_before_it_is_believed(
    followers: int, views: int, likes: int, previous: int | None, problem: str | None
) -> None:
    found = social_problem(
        followers=followers, views=views, likes=likes, previous_followers=previous
    )
    assert (found is None) if problem is None else (found is not None and problem in found)


def test_backoff_grows_then_stops_at_the_cap() -> None:
    waits = [backoff(attempt, 0.0) for attempt in range(1, 10)]
    assert waits[0] == timedelta(seconds=15)
    assert waits[1] == timedelta(seconds=30)
    assert all(later >= earlier for earlier, later in itertools.pairwise(waits))
    assert waits[-1] == BACKOFF_CAP


def test_jitter_spreads_retries_by_at_most_a_quarter() -> None:
    assert backoff(3, 0.0) == timedelta(seconds=60)
    assert timedelta(seconds=60) < backoff(3, 0.999) < timedelta(seconds=75)
