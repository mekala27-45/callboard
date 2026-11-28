"""Decides what every figure may say about itself. The only writer of figure_status.

A cell is one number: revenue for a creator, day and type; clicks for an account and day; a
social metric for an account and day. Each refresh recomputes whole days from the base tables
in one statement, so a cell never holds a value that its status was not decided for.

Callers take lock_days first and write their rows and call the refresh in one transaction.
Without the lock, two deliveries for the same day could each refresh from a view of the
table that misses the other's rows, and the later commit would leave the cell wrong.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain.days import day_close, day_start
from callboard.domain.terms import SOCIAL_METRICS, RevenueType
from callboard.settings import AGENCY_TZ

GRACE = timedelta(hours=4)  # the statement for a day is due by 4 AM the next day
SETTLE = timedelta(minutes=20)  # after the source arrives, time for a requested redelivery
SOCIAL_FRESH = timedelta(hours=26)  # one daily pull plus two hours of slack
SOCIAL_FINAL = timedelta(hours=48)  # platforms adjust a day for about two days after it closes

_UPSERT = """
ON CONFLICT (kind, creator_id, COALESCE(account_id, 0), day, sub_key) DO UPDATE SET
    status = EXCLUDED.status,
    reason = EXCLUDED.reason,
    value = EXCLUDED.value,
    value_net = EXCLUDED.value_net,
    count = EXCLUDED.count,
    control_value = EXCLUDED.control_value,
    control_count = EXCLUDED.control_count,
    source = EXCLUDED.source,
    pulled_at = EXCLUDED.pulled_at,
    run_id = EXCLUDED.run_id,
    checked_at = EXCLUDED.checked_at,
    first_verified_at = COALESCE(f.first_verified_at, EXCLUDED.first_verified_at),
    restated_at = CASE
        WHEN f.value IS DISTINCT FROM EXCLUDED.value
             AND EXCLUDED.day = ANY(CAST(:restatable AS date[]))
        THEN EXCLUDED.checked_at
        ELSE f.restated_at
    END
"""

_REVENUE = (
    """
WITH days AS (
    SELECT * FROM unnest(CAST(:days AS date[]), CAST(:deadlines AS timestamptz[]))
        AS d(day, deadline)
), grid AS (
    SELECT c.id AS creator_id, d.day, d.deadline, k.type
    FROM app.creators c
    CROSS JOIN days d
    CROSS JOIN unnest(CAST(:types AS text[])) AS k(type)
    WHERE d.day >= c.start_date
      AND (CAST(:creator_ids AS bigint[]) IS NULL OR c.id = ANY(CAST(:creator_ids AS bigint[])))
), decided AS (
    SELECT
        g.creator_id, g.day, g.type, g.deadline,
        COALESCE(r.event_count, 0) AS event_count,
        COALESCE(r.event_gross, 0) AS event_gross,
        COALESCE(r.event_net, 0) AS event_net,
        COALESCE(r.line_count, 0) AS line_count,
        COALESCE(r.line_gross, 0) AS line_gross,
        COALESCE(r.missing_count, 0) AS missing,
        COALESCE(r.extra_count, 0) AS extra,
        COALESCE(r.amount_diff_count, 0) AS differing,
        s.id IS NOT NULL AS has_statement,
        s.received_at,
        s.run_id,
        CASE
            WHEN s.id IS NULL THEN 'unverified'
            WHEN COALESCE(r.missing_count, 0) = 0
                 AND COALESCE(r.extra_count, 0) = 0
                 AND COALESCE(r.amount_diff_count, 0) = 0
                 AND COALESCE(r.event_net, 0) = COALESCE(r.line_net, 0) THEN 'verified'
            WHEN :now < GREATEST(g.deadline, s.received_at + :settle) THEN 'unverified'
            ELSE 'mismatch'
        END AS status
    FROM grid g
    LEFT JOIN app.revenue_reconciliation(:first, :last) r
        ON r.creator_id = g.creator_id AND r.day = g.day AND r.type = g.type
    LEFT JOIN app.statements s ON s.day = g.day AND s.current
)
INSERT INTO app.figure_status AS f
    (kind, creator_id, account_id, day, sub_key, status, reason, value, value_net, count,
     control_value, control_count, source, pulled_at, run_id, checked_at, first_verified_at)
SELECT
    'revenue', creator_id, NULL, day, type, status,
    CASE
        WHEN NOT has_statement AND :now < deadline
            THEN 'The statement for ' || to_char(day, 'FMDD FMMonth') || ' is not in yet.'
        WHEN NOT has_statement
            THEN 'The statement for ' || to_char(day, 'FMDD FMMonth')
                 || ' is late. It was due by 4 AM.'
        WHEN status = 'verified' THEN 'Events match the statement.'
        WHEN status = 'unverified'
            THEN 'Events and the statement differ. The day is still settling.'
        ELSE 'Events and the statement differ: ' || missing || ' missing, ' || extra
             || ' extra, ' || differing || ' with another amount.'
    END,
    event_gross, event_net, event_count,
    CASE WHEN has_statement THEN line_gross END,
    CASE WHEN has_statement THEN line_count END,
    CASE WHEN has_statement THEN 'subscription statement' ELSE 'subscription events' END,
    received_at, run_id, :now,
    CASE WHEN status = 'verified' THEN CAST(:now AS timestamptz) END
FROM decided
"""
    + _UPSERT
)

_CLICKS = (
    """
WITH days AS (
    SELECT * FROM unnest(CAST(:days AS date[]), CAST(:deadlines AS timestamptz[]),
                         CAST(:closes AS timestamptz[])) AS d(day, deadline, closes_at)
), grid AS (
    SELECT a.id AS account_id, a.creator_id, d.day, d.deadline, d.closes_at
    FROM app.accounts a
    CROSS JOIN days d
    WHERE d.day >= a.opened_on
      AND (CAST(:account_ids AS bigint[]) IS NULL OR a.id = ANY(CAST(:account_ids AS bigint[])))
), decided AS (
    SELECT
        g.account_id, g.creator_id, g.day, g.closes_at,
        COALESCE(r.event_count, 0) AS event_count,
        r.summary_count,
        r.summary_pulled_at,
        CASE
            WHEN r.summary_count IS NULL THEN 'unverified'
            WHEN COALESCE(r.event_count, 0) = r.summary_count THEN 'verified'
            WHEN :now < GREATEST(g.deadline, r.summary_pulled_at + :settle) THEN 'unverified'
            ELSE 'mismatch'
        END AS status
    FROM grid g
    LEFT JOIN app.click_reconciliation(:first, :last) r
        ON r.account_id = g.account_id AND r.day = g.day
)
INSERT INTO app.figure_status AS f
    (kind, creator_id, account_id, day, sub_key, status, reason, value, value_net, count,
     control_value, control_count, source, pulled_at, run_id, checked_at, first_verified_at)
SELECT
    'clicks', creator_id, account_id, day, 'clicks', status,
    CASE
        WHEN summary_count IS NULL AND :now < closes_at THEN 'The day has not closed yet.'
        WHEN summary_count IS NULL
            THEN 'The link service has not reported ' || to_char(day, 'FMDD FMMonth') || ' yet.'
        WHEN status = 'verified' THEN 'Clicks match the link service count.'
        WHEN status = 'unverified'
            THEN 'Our clicks and the link service count differ. The day is still settling.'
        ELSE 'We hold ' || event_count || ' clicks. The link service counted '
             || summary_count || '.'
    END,
    event_count, NULL, event_count,
    summary_count, summary_count,
    CASE WHEN summary_count IS NULL THEN 'link events' ELSE 'link service summary' END,
    summary_pulled_at, NULL, :now,
    CASE WHEN status = 'verified' THEN CAST(:now AS timestamptz) END
FROM decided
"""
    + _UPSERT
)

_SOCIAL = (
    """
WITH days AS (
    SELECT * FROM unnest(CAST(:days AS date[]), CAST(:finals AS timestamptz[])) AS d(day, final_at)
), grid AS (
    SELECT a.id AS account_id, a.creator_id, a.platform, d.day, d.final_at
    FROM app.accounts a
    CROSS JOIN days d
    WHERE d.day >= a.opened_on
      AND (CAST(:account_ids AS bigint[]) IS NULL OR a.id = ANY(CAST(:account_ids AS bigint[])))
), decided AS (
    SELECT
        g.account_id, g.creator_id, g.platform, g.day, g.final_at,
        s.id IS NOT NULL AS has_snapshot,
        s.followers, s.views, s.likes, s.pulled_at, s.run_id, s.sane, s.note,
        i.state AS integration_state,
        CASE
            WHEN s.id IS NULL OR NOT s.sane THEN 'unverified'
            WHEN s.pulled_at >= g.final_at THEN 'verified'
            WHEN :now - s.pulled_at <= :fresh THEN 'verified'
            ELSE 'stale'
        END AS status
    FROM grid g
    LEFT JOIN app.social_snapshots s ON s.account_id = g.account_id AND s.day = g.day
    JOIN app.integrations i ON i.kind = g.platform
)
INSERT INTO app.figure_status AS f
    (kind, creator_id, account_id, day, sub_key, status, reason, value, value_net, count,
     control_value, control_count, source, pulled_at, run_id, checked_at, first_verified_at)
SELECT
    'social', creator_id, account_id, day, k.metric, status,
    CASE
        WHEN NOT has_snapshot AND integration_state <> 'ok'
            THEN initcap(platform) || ' is not connected. Nothing was pulled for this day.'
        WHEN NOT has_snapshot THEN 'No snapshot for this day yet.'
        WHEN NOT sane THEN COALESCE(note, 'The value failed a sanity check and needs a look.')
        WHEN status = 'stale'
            THEN 'Last pulled ' || to_char(pulled_at AT TIME ZONE :tz, 'FMDD FMMonth HH24:MI')
                 || '. The platform may have adjusted it since.'
        WHEN pulled_at >= final_at THEN 'Final figure from the platform.'
        ELSE 'Pulled within the last 26 hours. The platform may still adjust it.'
    END,
    CASE k.metric WHEN 'followers' THEN followers WHEN 'views' THEN views ELSE likes END,
    NULL, NULL, NULL, NULL,
    platform, pulled_at, run_id, :now,
    CASE WHEN status = 'verified' THEN CAST(:now AS timestamptz) END
FROM decided
CROSS JOIN unnest(CAST(:metrics AS text[])) AS k(metric)
"""
    + _UPSERT
)


def lock_days(db: Session, kind: str, days: Iterable[date]) -> None:
    """Serialise writers of the same kind and day until the transaction ends."""
    for day in sorted(set(days)):
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"cells:{kind}:{day}"}
        )


def _connected_at(db: Session, kind: str) -> datetime | None:
    return db.scalar(select(m.Integration.connected_at).where(m.Integration.kind == kind))


def _restatable(days: Sequence[date], now: datetime, live_since: datetime | None) -> list[date]:
    """Days where a changed value counts as a restatement: the day was live when it closed,
    and its grace period is over. History loaded later is a first load, not a restatement."""
    if live_since is None:
        return []
    return [d for d in days if day_start(d) >= live_since and now >= day_close(d) + GRACE]


def refresh_revenue(
    db: Session,
    days: Iterable[date],
    now: datetime,
    creator_ids: Iterable[int] | None = None,
) -> None:
    """Recompute revenue cells for whole days. `creator_ids` narrows it to the creators a
    delivery touched, so one tip does not rewrite every creator's row for the day."""
    wanted = sorted(set(days))
    if not wanted:
        return
    db.execute(
        text(_REVENUE),
        {
            "creator_ids": sorted(set(creator_ids)) if creator_ids is not None else None,
            "days": wanted,
            "deadlines": [day_close(d) + GRACE for d in wanted],
            "types": [t.value for t in RevenueType],
            "first": wanted[0],
            "last": wanted[-1],
            "now": now,
            "settle": SETTLE,
            "restatable": _restatable(wanted, now, _connected_at(db, "subscriptions")),
        },
    )


def refresh_clicks(
    db: Session,
    days: Iterable[date],
    now: datetime,
    account_ids: Iterable[int] | None = None,
) -> None:
    wanted = sorted(set(days))
    if not wanted:
        return
    db.execute(
        text(_CLICKS),
        {
            "account_ids": sorted(set(account_ids)) if account_ids is not None else None,
            "days": wanted,
            "deadlines": [day_close(d) + GRACE for d in wanted],
            "closes": [day_close(d) for d in wanted],
            "first": wanted[0],
            "last": wanted[-1],
            "now": now,
            "settle": SETTLE,
            "restatable": _restatable(wanted, now, _connected_at(db, "links")),
        },
    )


def refresh_social(
    db: Session,
    days: Iterable[date],
    now: datetime,
    account_ids: Sequence[int] | None = None,
) -> None:
    """Only closed days. A social day is reported by the platform once it has ended."""
    wanted = sorted({d for d in days if day_close(d) <= now})
    if not wanted:
        return
    db.execute(
        text(_SOCIAL),
        {
            "days": wanted,
            "finals": [day_close(d) + SOCIAL_FINAL for d in wanted],
            "account_ids": list(account_ids) if account_ids is not None else None,
            "metrics": list(SOCIAL_METRICS),
            "now": now,
            "fresh": SOCIAL_FRESH,
            "tz": AGENCY_TZ,
            "restatable": [],
        },
    )
