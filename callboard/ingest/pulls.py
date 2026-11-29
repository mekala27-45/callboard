"""The connectors that pull, and the two that ask a vendor to send again.

Each one keeps a cursor, commits the cursor with the rows it covers, and treats the vendor's
answers as four plain outcomes: go on, wait, give up until a person reconnects, or set the
batch aside because its shape is not one we know.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any

import httpx2
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.db.session import affected
from callboard.db.state import get_state, history_start, set_state
from callboard.domain.days import day_range, day_start, local_day
from callboard.domain.sanity import social_problem
from callboard.ingest import integrations
from callboard.ingest.payloads import (
    MetricsPage,
    PostsPage,
    RedeliveryAccepted,
    ReplayAccepted,
    SummaryPage,
    UnknownShape,
    guard,
)
from callboard.ingest.quarantine import resolve_pull_letters, set_aside
from callboard.ingest.statement import ParsedStatement, parse_statement
from callboard.ingest.vendor import NeedsReconnect, Vendor, VendorThrottled, VendorUnavailable
from callboard.queue.jobs import enqueue, hold_integration
from callboard.queue.worker import GiveUp, RetryLater, Run, handler
from callboard.settings import AGENCY_TZ
from callboard.trust import breaks, cells

REDELIVERY_CHUNK = 500
SETTLING_DAYS = 3  # how many closed days the daily pulls look back over


@contextmanager
def vendor_outcomes(run: Run, kind: str, what: str) -> Iterator[None]:
    """Turn what a vendor did into what the job should do next."""
    try:
        yield
    except VendorThrottled as throttled:
        until = run.now() + throttled.wait
        with run.ctx.sessions.begin() as side:
            hold_integration(side, kind, until=until)
        raise RetryLater(throttled.wait, f"{kind} asked us to wait.") from throttled
    except NeedsReconnect as refused:
        raise GiveUp(str(refused)) from refused
    except UnknownShape as shape:
        # Written in its own transaction: the job's own work is about to be rolled back.
        with run.ctx.sessions.begin() as side:
            set_aside(
                side,
                kind="schema",
                source=kind,
                reference=what,
                payload=shape.raw,
                reason=shape.problem,
                now=run.now(),
            )
        integrations.note_failure(run.ctx, kind, f"Unknown shape in {what}: {shape.problem}")
        raise GiveUp(f"{kind} sent {what} in a shape we do not know: {shape.problem}") from shape


def _json(response: httpx2.Response, what: str) -> Any:
    if response.status_code >= 400:
        raise VendorUnavailable(f"The vendor answered {response.status_code} for {what}.")
    try:
        return response.json()
    except ValueError as exc:
        raise UnknownShape(what, "The answer is not JSON.", response.text[:2000]) from exc


def _range(run: Run, db: Session) -> tuple[date, date]:
    """The days a pull covers: what the job asks for, or the closed days still settling."""
    today = local_day(run.now())
    payload = run.job.payload
    last = date.fromisoformat(payload["last"]) if "last" in payload else today - timedelta(days=1)
    first = (
        date.fromisoformat(payload["first"])
        if "first" in payload
        else last - timedelta(days=SETTLING_DAYS - 1)
    )
    return max(first, history_start(db)), min(last, today - timedelta(days=1))


def _finish(run: Run, kind: str, what: str) -> None:
    integrations.note_success(run.ctx, kind)
    resolve_pull_letters(run.db, kind, what, run.now())


@handler("pull_posts")
def pull_posts(run: Run) -> None:
    platform = str(run.job.payload["platform"])
    db = run.db
    vendor = Vendor(run.ctx, platform)
    since = day_start(history_start(db))
    accounts = db.scalars(
        select(m.Account).where(m.Account.platform == platform).order_by(m.Account.id)
    ).all()
    with vendor_outcomes(run, platform, "posts"):
        for account in accounts:
            if account.posts_pulled_at and account.posts_pulled_at >= run.job.created_at:
                continue  # finished before this job was asked to wait
            _posts_of(run, vendor, account, since)
    _finish(run, platform, "posts")


def _posts_of(run: Run, vendor: Vendor, account: m.Account, since: datetime) -> None:
    db = run.db
    path = f"/social/v1/{account.platform}/accounts/{account.ref}/posts"
    while True:
        params = (
            {"cursor": account.posts_cursor}
            if account.posts_cursor
            else {"since": since.isoformat()}
        )
        response = vendor.get(path, params)
        if response.status_code == 404:
            account.posts_error = "The platform does not know this account."
            db.commit()
            return
        page = guard(PostsPage, _json(response, "posts"), "posts")
        now = run.now()
        rows = [
            {
                "account_id": account.id,
                "upstream_id": post.id,
                "format": post.format.value,
                "published_at": post.published_at,
                "day": local_day(post.published_at),
                "seen_at": now,
            }
            for post in page.data
        ]
        if rows:
            # A post seen twice, in overlapping pages or after a resumed pull, is one post.
            written = db.execute(
                text(
                    """
                    INSERT INTO app.posts
                        (account_id, upstream_id, format, published_at, day, seen_at)
                    VALUES (:account_id, :upstream_id, :format, :published_at, :day, :seen_at)
                    ON CONFLICT (account_id, upstream_id) DO NOTHING
                    """
                ),
                rows,
            )
            run.rows_written += affected(written)
        run.rows_read += len(rows)
        account.posts_cursor = page.cursor
        if not page.has_more:
            account.posts_complete_through = page.as_of
            account.posts_pulled_at = now
            account.posts_error = None
        # The cursor moves in the same commit as the rows it covers. A failure on the next
        # page resumes from here and writes nothing twice.
        db.commit()
        run.heartbeat()
        if not page.has_more:
            return


@handler("pull_metrics")
def pull_metrics(run: Run) -> None:
    platform = str(run.job.payload["platform"])
    db = run.db
    vendor = Vendor(run.ctx, platform)
    first, last = _range(run, db)
    if first > last:
        return
    accounts = db.scalars(
        select(m.Account).where(m.Account.platform == platform).order_by(m.Account.id)
    ).all()
    with vendor_outcomes(run, platform, "metrics"):
        for account in accounts:
            if account.metrics_pulled_at and account.metrics_pulled_at >= run.job.created_at:
                continue
            _metrics_of(run, vendor, account, max(first, account.opened_on), last)
    _finish(run, platform, "metrics")


def _metrics_of(run: Run, vendor: Vendor, account: m.Account, first: date, last: date) -> None:
    db = run.db
    if first > last:
        return
    path = f"/social/v1/{account.platform}/accounts/{account.ref}/metrics"
    span = f"{first}|{last}|"
    cursor = None
    if account.metrics_cursor and account.metrics_cursor.startswith(span):
        cursor = account.metrics_cursor[len(span) :]
    while True:
        params = {"from": first.isoformat(), "to": last.isoformat(), "tz": AGENCY_TZ}
        if cursor:
            params["cursor"] = cursor
        response = vendor.get(path, params)
        if response.status_code == 404:
            account.metrics_error = "The platform does not know this account."
            db.commit()
            return
        raw = _json(response, "metrics")
        page = guard(MetricsPage, raw, "metrics")
        if page.tz != AGENCY_TZ:
            raise UnknownShape("metrics", f"Days are reported in {page.tz}.", raw)
        now = run.now()
        known = dict(
            db.execute(
                select(m.SocialSnapshot.day, m.SocialSnapshot.followers).where(
                    m.SocialSnapshot.account_id == account.id,
                    m.SocialSnapshot.day.between(first - timedelta(days=1), last),
                )
            ).all()
        )
        rows = []
        for row in page.data:
            problem = social_problem(
                followers=row.followers,
                views=row.views,
                likes=row.likes,
                previous_followers=known.get(row.day - timedelta(days=1)),
            )
            known[row.day] = row.followers
            rows.append(
                {
                    "account_id": account.id,
                    "day": row.day,
                    "followers": row.followers,
                    "views": row.views,
                    "likes": row.likes,
                    "pulled_at": now,
                    "run_id": run.run_id,
                    "sane": problem is None,
                    "note": problem,
                }
            )
        if rows:
            db.execute(
                text(
                    """
                    INSERT INTO app.social_snapshots
                        (account_id, day, followers, views, likes, pulled_at, run_id, sane, note)
                    VALUES (:account_id, :day, :followers, :views, :likes, :pulled_at, :run_id,
                            :sane, :note)
                    ON CONFLICT (account_id, day) DO UPDATE SET
                        followers = EXCLUDED.followers, views = EXCLUDED.views,
                        likes = EXCLUDED.likes, pulled_at = EXCLUDED.pulled_at,
                        run_id = EXCLUDED.run_id, sane = EXCLUDED.sane, note = EXCLUDED.note
                    """
                ),
                rows,
            )
        run.rows_read += len(rows)
        run.rows_written += len(rows)
        cursor = page.next_cursor
        account.metrics_cursor = span + cursor if cursor else None
        if not cursor:
            account.metrics_pulled_at = now
            account.metrics_error = None
            # Refresh every day that was asked for, not only the days that came back. A day
            # the platform left out must end up saying so.
            cells.refresh_social(db, day_range(first, last), now, account_ids=[account.id])
        db.commit()
        run.heartbeat()
        if not cursor:
            return


@handler("pull_statement")
def pull_statement(run: Run) -> None:
    db = run.db
    first, last = _range(run, db)
    have = set(
        db.scalars(
            select(m.Statement.day).where(m.Statement.current, m.Statement.day.between(first, last))
        )
    )
    vendor = Vendor(run.ctx, "subscriptions")
    with vendor_outcomes(run, "subscriptions", "statement"):
        for day in day_range(first, last):
            if day in have:
                continue
            response = vendor.get(f"/subscriptions/v1/statements/{day}", {"tz": AGENCY_TZ})
            if response.status_code == 404:
                continue  # not out yet. The sweep and the late statement alert watch the clock.
            if response.status_code >= 400:
                raise VendorUnavailable(f"The vendor answered {response.status_code}.")
            parsed = parse_statement(response.text, expected_day=day, expected_tz=AGENCY_TZ)
            store_statement(run, parsed, source="export")
            db.commit()
            run.heartbeat()
    _finish(run, "subscriptions", "statement")


@handler("store_uploaded_statement")
def store_uploaded_statement(run: Run) -> None:
    """A statement that the browser job downloaded from the portal and handed in.

    It takes the same road as a statement that was pulled: parsed whole, then every revenue
    cell of its day is decided against it. A statement we already hold changes nothing.
    """
    day = date.fromisoformat(run.job.payload["day"])
    parsed = parse_statement(run.job.payload["body"], expected_day=day, expected_tz=AGENCY_TZ)
    held = run.db.scalar(
        select(m.Statement.checksum).where(m.Statement.day == day, m.Statement.current)
    )
    if held != parsed.checksum:
        store_statement(run, parsed, source="portal")
    run.db.commit()


def store_statement(run: Run, parsed: ParsedStatement, *, source: str) -> None:
    """Keep a statement and decide every revenue cell of its day against it."""
    db = run.db
    now = run.now()
    refs = {line.creator for line in parsed.lines}
    creators = dict(
        db.execute(select(m.Creator.ref, m.Creator.id).where(m.Creator.ref.in_(refs))).all()
    )
    unknown = sorted(refs - set(creators))
    if unknown:
        raise UnknownShape("statement", f"Unknown creator reference: {', '.join(unknown)}", unknown)

    cells.lock_days(db, "revenue", [parsed.day])
    version = (
        db.scalar(select(func.max(m.Statement.version)).where(m.Statement.day == parsed.day)) or 0
    ) + 1
    db.execute(
        text("UPDATE app.statements SET current = false WHERE day = :day AND current"),
        {"day": parsed.day},
    )
    statement = m.Statement(
        day=parsed.day,
        version=version,
        current=True,
        row_count=len(parsed.lines),
        checksum=parsed.checksum,
        timezone=parsed.timezone,
        period_start=parsed.period_start,
        period_end=parsed.period_end,
        received_at=now,
        source=source,
        run_id=run.run_id,
    )
    db.add(statement)
    db.flush()
    if parsed.lines:
        db.execute(
            text(
                """
                INSERT INTO app.statement_lines
                    (statement_id, event_id, creator_id, type, gross_cents, fee_cents, net_cents,
                     occurred_at)
                VALUES (:statement_id, :event_id, :creator_id, :type, :gross_cents, :fee_cents,
                        :net_cents, :occurred_at)
                """
            ),
            [
                {
                    "statement_id": statement.id,
                    "event_id": line.event_id,
                    "creator_id": creators[line.creator],
                    "type": line.type,
                    "gross_cents": line.gross_cents,
                    "fee_cents": line.fee_cents,
                    "net_cents": line.net_cents,
                    "occurred_at": line.occurred_at,
                }
                for line in parsed.lines
            ],
        )
    run.rows_read += len(parsed.lines)
    run.rows_written += len(parsed.lines)
    cells.refresh_revenue(db, [parsed.day], now)
    breaks.sync_breaks(db, "revenue", [parsed.day], now)

    # A day that began before we were connected had no webhooks sent to us for some or all
    # of its hours. Its events are fetched by id from the statement, through the same
    # redelivery route a repair uses. That includes the day we connected on.
    connected = db.scalar(
        select(m.Integration.connected_at).where(m.Integration.kind == "subscriptions")
    )
    if parsed.lines and connected and day_start(parsed.day) < connected:
        enqueue(
            db,
            type="request_redelivery",
            now=now,
            payload={"day": parsed.day.isoformat()},
            dedupe_key=f"repair:revenue:{parsed.day}",
            integration="subscriptions",
        )


@handler("request_redelivery")
def request_redelivery(run: Run) -> None:
    """Ask the subscription platform to send again every event its statement lists and we lack."""
    db = run.db
    day = date.fromisoformat(run.job.payload["day"])
    missing = list(
        db.scalars(
            text(
                """
                SELECT l.event_id
                FROM app.statement_lines l
                JOIN app.statements s ON s.id = l.statement_id AND s.current
                LEFT JOIN app.revenue_events e ON e.event_id = l.event_id
                WHERE s.day = :day AND e.id IS NULL
                ORDER BY l.event_id
                """
            ),
            {"day": day},
        )
    )
    if not missing:
        return
    vendor = Vendor(run.ctx, "subscriptions")
    refused: list[str] = []
    with vendor_outcomes(run, "subscriptions", "redelivery"):
        for start in range(0, len(missing), REDELIVERY_CHUNK):
            chunk = missing[start : start + REDELIVERY_CHUNK]
            response = vendor.post("/subscriptions/v1/redeliveries", {"event_ids": chunk})
            answer = guard(RedeliveryAccepted, _json(response, "redelivery"), "redelivery")
            refused += answer.unknown
            run.rows_read += len(chunk)
            run.rows_written += answer.accepted
    breaks.mark_repair_requested(db, "revenue", day, run.now())
    if refused:
        breaks.mark_unrepairable(db, day, refused)
    _finish(run, "subscriptions", "redelivery")


@handler("pull_link_summary")
def pull_link_summary(run: Run) -> None:
    db = run.db
    first, last = _range(run, db)
    vendor = Vendor(run.ctx, "links")
    connected = db.scalar(select(m.Integration.connected_at).where(m.Integration.kind == "links"))
    with vendor_outcomes(run, "links", "summary"):
        for day in day_range(first, last):
            expected = db.scalar(
                select(func.count()).select_from(m.Account).where(m.Account.opened_on <= day)
            )
            held = db.scalar(
                select(func.count()).select_from(m.LinkSummary).where(m.LinkSummary.day == day)
            )
            if expected == held:
                continue
            if not _summary_of(run, vendor, day):
                continue
            now = run.now()
            cells.lock_days(db, "clicks", [day])
            cells.refresh_clicks(db, [day], now)
            breaks.sync_breaks(db, "clicks", [day], now)
            if connected and day_start(day) < connected:
                enqueue(
                    db,
                    type="request_click_replay",
                    now=now,
                    payload={"day": day.isoformat()},
                    dedupe_key=f"repair:clicks:{day}",
                    integration="links",
                )
            db.commit()
            run.heartbeat()
    _finish(run, "links", "summary")


def _summary_of(run: Run, vendor: Vendor, day: date) -> bool:
    """Store the link service's count for every link on one day. False when the day is not ready."""
    db = run.db
    accounts = dict(db.execute(select(m.Account.ref, m.Account.id)).all())
    cursor: str | None = None
    while True:
        params = {"day": day.isoformat(), "tz": AGENCY_TZ}
        if cursor:
            params["cursor"] = cursor
        response = vendor.get("/links/v1/summary", params)
        if response.status_code == 404:
            return False
        raw = _json(response, "summary")
        page = guard(SummaryPage, raw, "summary")
        unknown = sorted({row.link for row in page.data} - set(accounts))
        if page.day != day or page.tz != AGENCY_TZ or unknown:
            raise UnknownShape("summary", "The summary is for another day, zone or link.", raw)
        now = run.now()
        rows = [
            {
                "account_id": accounts[row.link],
                "day": day,
                "clicks": row.clicks,
                "pulled_at": now,
                "run_id": run.run_id,
            }
            for row in page.data
        ]
        if rows:
            db.execute(
                text(
                    """
                    INSERT INTO app.link_summaries (account_id, day, clicks, pulled_at, run_id)
                    VALUES (:account_id, :day, :clicks, :pulled_at, :run_id)
                    ON CONFLICT (account_id, day) DO UPDATE SET
                        clicks = EXCLUDED.clicks, pulled_at = EXCLUDED.pulled_at,
                        run_id = EXCLUDED.run_id
                    """
                ),
                rows,
            )
        run.rows_read += len(rows)
        run.rows_written += len(rows)
        cursor = page.next_cursor
        if not cursor:
            return True


@handler("request_click_replay")
def request_click_replay(run: Run) -> None:
    """Ask the link service to send a day's clicks again, for the links that do not add up."""
    db = run.db
    day = date.fromisoformat(run.job.payload["day"])
    broken = list(
        db.scalars(
            text(
                """
                SELECT a.ref
                FROM app.reconciliation_breaks b
                JOIN app.accounts a ON a.id = b.account_id
                WHERE b.kind = 'clicks' AND b.day = :day AND b.state <> 'closed'
                ORDER BY a.ref
                """
            ),
            {"day": day},
        )
    )
    vendor = Vendor(run.ctx, "links")
    with vendor_outcomes(run, "links", "replay"):
        # With no break on record this is the first load of a day from before we connected.
        body = {"day": day.isoformat(), "links": broken or None}
        answer = guard(
            ReplayAccepted, _json(vendor.post("/links/v1/replays", body), "replay"), "replay"
        )
        run.rows_written += answer.accepted
    breaks.mark_repair_requested(db, "clicks", day, run.now())
    _finish(run, "links", "replay")


def request_history(db: Session, now: datetime) -> bool:
    """Queue the first backfill. It uses the same connectors as live data, over a wider range."""
    state = get_state(db, "history")
    if state is None or state.get("requested_at"):
        return False
    first = state["start"]
    last = (local_day(now) - timedelta(days=1)).isoformat()
    span = {"first": first, "last": last}
    for platform in sorted(set(db.scalars(select(m.Account.platform)))):
        enqueue(
            db, type="pull_posts", now=now, payload={"platform": platform}, integration=platform
        )
        enqueue(
            db,
            type="pull_metrics",
            now=now,
            payload={"platform": platform, **span},
            integration=platform,
        )
    enqueue(db, type="pull_statement", now=now, payload=span, integration="subscriptions")
    enqueue(db, type="pull_link_summary", now=now, payload=span, integration="links")
    set_state(db, "history", {**state, "requested_at": now.isoformat()}, now)
    return True
