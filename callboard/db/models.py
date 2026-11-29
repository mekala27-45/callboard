"""The app schema. The simulator keeps its own tables in its own schema and is not modelled here.

Constraints do real work in this file: unique keys make ingestion idempotent, checks hold the
vocabulary and the money rules, and partial unique indexes allow one open alert or one open
break per subject.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from callboard.domain import health as h
from callboard.domain import terms as t
from callboard.domain import triage as tr

SCHEMA = "app"
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING)
    type_annotation_map = {
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        datetime: DateTime(timezone=True),
    }


Id = Annotated[int, mapped_column(BigInteger, Identity(), primary_key=True)]
PersonRef = Annotated[int, mapped_column(BigInteger, ForeignKey("app.people.id"))]


def one_of(column: str, values: type[StrEnum] | tuple[str, ...], name: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({t.sql_list(values)})", name=name)


class Person(Base):
    __tablename__ = "people"
    __table_args__ = (one_of("role", t.Role, "role"),)

    id: Mapped[Id]
    email: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime]


class SessionRow(Base):
    __tablename__ = "sessions"

    # The key is a hash of the cookie value, so a database read does not yield a usable cookie.
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    person_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app.people.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]


class SignInAttempt(Base):
    __tablename__ = "sign_in_attempts"
    __table_args__ = (Index("ix_sign_in_attempts_subject_at", "subject_hash", "at"),)

    id: Mapped[Id]
    subject_hash: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime]
    ok: Mapped[bool] = mapped_column(Boolean)


class AuditEntry(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_at", "at"),)

    id: Mapped[Id]
    at: Mapped[datetime]
    actor_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.people.id"))
    actor_kind: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str] = mapped_column(Text)
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
    correlation_id: Mapped[str | None] = mapped_column(Text)


class Creator(Base):
    __tablename__ = "creators"
    __table_args__ = (
        one_of("status", t.CreatorStatus, "status"),
        CheckConstraint("commission_bps BETWEEN 0 AND 10000", name="commission_range"),
    )

    id: Mapped[Id]
    ref: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    niche: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    is_sandbox: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    manager_id: Mapped[PersonRef] = mapped_column(index=True)
    commission_bps: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("platform", "handle"),
        one_of("platform", t.Platform, "platform"),
        one_of("access_state", t.AccessState, "access_state"),
        one_of("health_state", t.HealthState, "health_state"),
        CheckConstraint(r"handle LIKE '%\_demo'", name="handle_is_demo"),
    )

    id: Mapped[Id]
    ref: Mapped[str] = mapped_column(Text, unique=True)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.creators.id"), index=True)
    platform: Mapped[str] = mapped_column(Text)
    handle: Mapped[str] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean)
    access_state: Mapped[str] = mapped_column(Text, server_default=text("'ok'"))
    health_state: Mapped[str] = mapped_column(Text, server_default=text("'ok'"))
    opened_on: Mapped[date] = mapped_column(Date)
    # Pull bookkeeping. The cursor moves in the same transaction as the rows it covers.
    posts_cursor: Mapped[str | None] = mapped_column(Text)
    posts_complete_through: Mapped[datetime | None]
    posts_pulled_at: Mapped[datetime | None]
    posts_error: Mapped[str | None] = mapped_column(Text)
    metrics_cursor: Mapped[str | None] = mapped_column(Text)
    metrics_pulled_at: Mapped[datetime | None]
    metrics_error: Mapped[str | None] = mapped_column(Text)


class PostingPlan(Base):
    __tablename__ = "posting_plans"
    __table_args__ = (
        UniqueConstraint("account_id", "format", "effective_from"),
        one_of("format", t.PostFormat, "format"),
        CheckConstraint("per_day BETWEEN 0 AND 50", name="per_day_range"),
    )

    id: Mapped[Id]
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    format: Mapped[str] = mapped_column(Text)
    per_day: Mapped[int] = mapped_column(SmallInteger)
    effective_from: Mapped[date] = mapped_column(Date)


class Ownership(Base):
    __tablename__ = "ownership"
    __table_args__ = (
        CheckConstraint("backup_id IS NULL OR backup_id <> primary_id", name="backup_differs"),
    )

    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app.accounts.id"), primary_key=True
    )
    primary_id: Mapped[PersonRef] = mapped_column(index=True)
    backup_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app.people.id"), index=True
    )
    handoff_note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    updated_at: Mapped[datetime]


class Absence(Base):
    """A person is out from one day to another, both included."""

    __tablename__ = "absences"
    __table_args__ = (
        CheckConstraint("last_day >= first_day", name="ends_after_it_starts"),
        Index("ix_absences_person_id_days", "person_id", "first_day", "last_day"),
    )

    id: Mapped[Id]
    person_id: Mapped[PersonRef]
    first_day: Mapped[date] = mapped_column(Date)
    last_day: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    created_by: Mapped[PersonRef]
    created_at: Mapped[datetime]


class HealthIncident(Base):
    """Trouble with one account: a warning, a restriction, a ban, or no way in."""

    __tablename__ = "health_incidents"
    __table_args__ = (
        one_of("kind", h.IncidentKind, "kind"),
        one_of("state", h.IncidentState, "state"),
        CheckConstraint("char_length(btrim(summary)) >= 10", name="summary_says_something"),
        # An active incident always has a date for the next look. An ended one has its end.
        CheckConstraint(
            f"state NOT IN ({t.sql_list(tuple(sorted(h.ACTIVE)))}) OR follow_up_due IS NOT NULL",
            name="active_has_a_follow_up",
        ),
        CheckConstraint(
            f"(state IN ({t.sql_list(tuple(sorted(h.ENDED)))})) = (ended_at IS NOT NULL)",
            name="ended_has_its_time",
        ),
    )

    id: Mapped[Id]
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.accounts.id"), index=True)
    kind: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, server_default=text("'open'"), index=True)
    summary: Mapped[str] = mapped_column(Text)
    platform_reference: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[PersonRef]
    opened_by: Mapped[PersonRef]
    opened_at: Mapped[datetime]
    follow_up_due: Mapped[date | None] = mapped_column(Date)
    ended_at: Mapped[datetime | None]
    updated_at: Mapped[datetime]
    # The same request sent twice opens one incident.
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)


class HealthIncidentEvent(Base):
    """The timeline of an incident. Append only, like the audit log."""

    __tablename__ = "health_incident_events"
    __table_args__ = (one_of("kind", ("opened", "note", "moved"), "kind"),)

    id: Mapped[Id]
    incident_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app.health_incidents.id"), index=True
    )
    at: Mapped[datetime]
    actor_id: Mapped[PersonRef]
    kind: Mapped[str] = mapped_column(Text)
    from_state: Mapped[str | None] = mapped_column(Text)
    to_state: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, server_default=text("''"))


class Integration(Base):
    __tablename__ = "integrations"
    __table_args__ = (
        one_of("kind", t.IntegrationKind, "kind"),
        one_of("state", t.IntegrationState, "state"),
    )

    id: Mapped[Id]
    kind: Mapped[str] = mapped_column(Text, unique=True)
    state: Mapped[str] = mapped_column(Text)
    # Both secrets are stored encrypted. Nothing returns them to a screen.
    credential_cipher: Mapped[str] = mapped_column(Text)
    credential_expires_at: Mapped[datetime | None]
    token_cipher: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None]
    connected_at: Mapped[datetime]
    last_success_at: Mapped[datetime | None]
    last_attempt_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    throttled_until: Mapped[datetime | None]
    owner_id: Mapped[PersonRef]
    backup_owner_id: Mapped[PersonRef]


class InboxDelivery(Base):
    __tablename__ = "inbox"
    __table_args__ = (
        # A delivery with a bad signature is recorded but never takes a delivery id, so a
        # forged request cannot make the real one look like a duplicate.
        Index(
            "uq_inbox_source_delivery_id",
            "source",
            "delivery_id",
            unique=True,
            postgresql_where=text("signature_ok"),
        ),
        Index("ix_inbox_received_at", "received_at"),
        one_of("source", ("subscriptions", "links"), "source"),
    )

    id: Mapped[Id]
    source: Mapped[str] = mapped_column(Text)
    delivery_id: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any] | None]
    body_sha256: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    signature_ok: Mapped[bool] = mapped_column(Boolean)
    received_at: Mapped[datetime]
    processed_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    duplicates: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str | None] = mapped_column(Text)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        one_of("status", t.JobStatus, "status"),
        Index("ix_jobs_status_run_after", "status", "run_after"),
        # At most one waiting job per key. The key frees when the job starts, so a request
        # that arrives during a run queues one more run and nothing is lost.
        Index(
            "uq_jobs_dedupe_key",
            "dedupe_key",
            unique=True,
            postgresql_where=text("status = 'queued'"),
        ),
    )

    id: Mapped[Id]
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    run_after: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, server_default=text("5"))
    lease_until: Mapped[datetime | None]
    leased_by: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str | None] = mapped_column(Text)
    integration: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (
        one_of("status", t.RunStatus, "status"),
        Index("ix_job_runs_job_type_started_at", "job_type", "started_at"),
        Index("ix_job_runs_started_at", "started_at"),
    )

    id: Mapped[Id]
    job_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app.jobs.id", ondelete="SET NULL")
    )
    job_type: Mapped[str] = mapped_column(Text)
    integration: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    rows_read: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    rows_written: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str] = mapped_column(Text)


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[Id]
    name: Mapped[str] = mapped_column(Text, unique=True)
    job_type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    integration: Mapped[str | None] = mapped_column(Text)
    cron: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[PersonRef]
    backup_owner_id: Mapped[PersonRef]
    runbook: Mapped[str] = mapped_column(Text)
    window_minutes: Mapped[int] = mapped_column(Integer)
    next_run_at: Mapped[datetime]
    last_enqueued_at: Mapped[datetime | None]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class DeadLetter(Base):
    __tablename__ = "dead_letters"
    __table_args__ = (
        one_of("kind", ("schema", "processing", "job"), "kind"),
        Index("ix_dead_letters_open", "created_at", postgresql_where=text("resolved_at IS NULL")),
    )

    id: Mapped[Id]
    kind: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    reference: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any] | None]
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime]
    replayed_at: Mapped[datetime | None]
    replayed_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.people.id"))
    resolved_at: Mapped[datetime | None]
    correlation_id: Mapped[str | None] = mapped_column(Text)


class SocialSnapshot(Base):
    __tablename__ = "social_snapshots"
    __table_args__ = (UniqueConstraint("account_id", "day"),)

    id: Mapped[Id]
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    day: Mapped[date] = mapped_column(Date)
    followers: Mapped[int] = mapped_column(BigInteger)
    views: Mapped[int] = mapped_column(BigInteger)
    likes: Mapped[int] = mapped_column(BigInteger)
    pulled_at: Mapped[datetime]
    run_id: Mapped[int | None] = mapped_column(BigInteger)
    # A negative value or an impossible jump is kept, flagged, and left out of every total
    # until a person has looked at it.
    sane: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    note: Mapped[str | None] = mapped_column(Text)


class Post(Base):
    __tablename__ = "posts"
    __table_args__ = (
        UniqueConstraint("account_id", "upstream_id"),
        one_of("format", t.PostFormat, "format"),
        Index("ix_posts_account_id_day_format", "account_id", "day", "format"),
    )

    id: Mapped[Id]
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    upstream_id: Mapped[str] = mapped_column(Text)
    format: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime]
    day: Mapped[date] = mapped_column(Date)
    seen_at: Mapped[datetime]


class RevenueEvent(Base):
    __tablename__ = "revenue_events"
    __table_args__ = (
        one_of("type", t.RevenueType, "type"),
        CheckConstraint("currency = 'USD'", name="currency"),
        CheckConstraint("net_cents = gross_cents - fee_cents", name="net_is_gross_less_fee"),
        CheckConstraint(
            "(type IN ('refund', 'chargeback') AND gross_cents < 0)"
            " OR (type NOT IN ('refund', 'chargeback') AND gross_cents > 0)",
            name="sign_follows_type",
        ),
        Index("ix_revenue_events_creator_id_day_type", "creator_id", "day", "type"),
        Index("ix_revenue_events_day", "day"),
    )

    id: Mapped[Id]
    event_id: Mapped[str] = mapped_column(Text, unique=True)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.creators.id"))
    type: Mapped[str] = mapped_column(Text)
    gross_cents: Mapped[int] = mapped_column(BigInteger)
    fee_cents: Mapped[int] = mapped_column(BigInteger)
    net_cents: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    fan_ref: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime]
    day: Mapped[date] = mapped_column(Date)
    received_at: Mapped[datetime]
    inbox_id: Mapped[int | None] = mapped_column(BigInteger)


class LinkClick(Base):
    __tablename__ = "link_clicks"
    __table_args__ = (Index("ix_link_clicks_account_id_day", "account_id", "day"),)

    id: Mapped[Id]
    event_id: Mapped[str] = mapped_column(Text, unique=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    occurred_at: Mapped[datetime]
    day: Mapped[date] = mapped_column(Date)
    received_at: Mapped[datetime]
    inbox_id: Mapped[int | None] = mapped_column(BigInteger)


class Statement(Base):
    __tablename__ = "statements"
    __table_args__ = (
        UniqueConstraint("day", "version"),
        Index("uq_statements_current_day", "day", unique=True, postgresql_where=text("current")),
        one_of("source", ("export", "portal"), "source"),
        CheckConstraint("row_count >= 0", name="row_count"),
    )

    id: Mapped[Id]
    day: Mapped[date] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer)
    current: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    row_count: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)
    period_start: Mapped[datetime]
    period_end: Mapped[datetime]
    received_at: Mapped[datetime]
    source: Mapped[str] = mapped_column(Text)
    run_id: Mapped[int | None] = mapped_column(BigInteger)


class StatementLine(Base):
    __tablename__ = "statement_lines"
    __table_args__ = (
        UniqueConstraint("statement_id", "event_id"),
        one_of("type", t.RevenueType, "type"),
        Index("ix_statement_lines_statement_id_creator_id", "statement_id", "creator_id"),
        Index("ix_statement_lines_event_id", "event_id"),
    )

    id: Mapped[Id]
    statement_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app.statements.id", ondelete="CASCADE")
    )
    event_id: Mapped[str] = mapped_column(Text)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.creators.id"))
    type: Mapped[str] = mapped_column(Text)
    gross_cents: Mapped[int] = mapped_column(BigInteger)
    fee_cents: Mapped[int] = mapped_column(BigInteger)
    net_cents: Mapped[int] = mapped_column(BigInteger)
    occurred_at: Mapped[datetime]


class LinkSummary(Base):
    """The link service's own count per link and day. The controlling source for clicks."""

    __tablename__ = "link_summaries"
    __table_args__ = (
        UniqueConstraint("account_id", "day"),
        CheckConstraint("clicks >= 0", name="clicks"),
    )

    id: Mapped[Id]
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    day: Mapped[date] = mapped_column(Date)
    clicks: Mapped[int] = mapped_column(Integer)
    pulled_at: Mapped[datetime]
    run_id: Mapped[int | None] = mapped_column(BigInteger)


class FigureCell(Base):
    """One number and what it can say about itself. The trust layer is the only writer."""

    __tablename__ = "figure_status"
    __table_args__ = (
        one_of("kind", t.FigureKind, "kind"),
        one_of("status", t.Status, "status"),
        Index(
            "uq_figure_status_cell",
            "kind",
            "creator_id",
            text("COALESCE(account_id, 0)"),
            "day",
            "sub_key",
            unique=True,
        ),
        Index("ix_figure_status_day_kind", "day", "kind"),
        Index("ix_figure_status_status", "status", postgresql_where=text("status <> 'verified'")),
    )

    id: Mapped[Id]
    kind: Mapped[str] = mapped_column(Text)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.creators.id"))
    account_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    day: Mapped[date] = mapped_column(Date)
    sub_key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    value: Mapped[int | None] = mapped_column(BigInteger)
    value_net: Mapped[int | None] = mapped_column(BigInteger)
    count: Mapped[int | None] = mapped_column(Integer)
    control_value: Mapped[int | None] = mapped_column(BigInteger)
    control_count: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(Text)
    pulled_at: Mapped[datetime | None]
    run_id: Mapped[int | None] = mapped_column(BigInteger)
    checked_at: Mapped[datetime]
    first_verified_at: Mapped[datetime | None]
    restated_at: Mapped[datetime | None]


class ReconciliationBreak(Base):
    __tablename__ = "reconciliation_breaks"
    __table_args__ = (
        one_of("kind", (t.FigureKind.REVENUE.value, t.FigureKind.CLICKS.value), "kind"),
        one_of("state", t.BreakState, "state"),
        Index(
            "uq_reconciliation_breaks_open_cell",
            "kind",
            "creator_id",
            text("COALESCE(account_id, 0)"),
            "day",
            "sub_key",
            unique=True,
            postgresql_where=text("state <> 'closed'"),
        ),
        Index("ix_reconciliation_breaks_creator_id_day", "creator_id", "day"),
    )

    id: Mapped[Id]
    kind: Mapped[str] = mapped_column(Text)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.creators.id"))
    account_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.accounts.id"))
    day: Mapped[date] = mapped_column(Date)
    sub_key: Mapped[str] = mapped_column(Text)
    missing_ids: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    extra_ids: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    amount_diffs: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    state: Mapped[str] = mapped_column(Text)
    opened_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    repair_attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_repair_at: Mapped[datetime | None]
    correlation_id: Mapped[str | None] = mapped_column(Text)


class AlertRule(Base):
    __tablename__ = "alert_rules"
    __table_args__ = (one_of("severity", t.Severity, "severity"),)

    id: Mapped[Id]
    key: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[PersonRef]
    backup_owner_id: Mapped[PersonRef]
    runbook: Mapped[str] = mapped_column(Text)
    threshold: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        one_of("state", t.AlertState, "state"),
        # One live alert per rule and subject. A condition that is still true updates the
        # alert it already opened.
        Index(
            "uq_alerts_live_subject",
            "rule_id",
            "subject",
            unique=True,
            postgresql_where=text("state <> 'resolved'"),
        ),
        Index("ix_alerts_opened_at", "opened_at"),
    )

    id: Mapped[Id]
    rule_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.alert_rules.id"))
    subject: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    state: Mapped[str] = mapped_column(Text)
    opened_at: Mapped[datetime]
    acknowledged_at: Mapped[datetime | None]
    acknowledged_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.people.id"))
    resolved_at: Mapped[datetime | None]
    resolved_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.people.id"))
    correlation_id: Mapped[str | None] = mapped_column(Text)


class MonitorCheck(Base):
    __tablename__ = "monitor_checks"
    __table_args__ = (Index("ix_monitor_checks_at", "at"),)

    id: Mapped[Id]
    at: Mapped[datetime]
    ok: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(Text)
    commit: Mapped[str | None] = mapped_column(Text)
    checks: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))


class Release(Base):
    __tablename__ = "releases"

    id: Mapped[Id]
    version: Mapped[str] = mapped_column(Text)
    commit: Mapped[str] = mapped_column(Text, unique=True)
    first_seen_at: Mapped[datetime]


class SystemState(Base):
    """Small facts the processes share: the last scheduler tick, the backfill marker."""

    __tablename__ = "system_state"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_at: Mapped[datetime]


class ModelCall(Base):
    """The ledger of calls to the model: what was asked for, how it ended, what it cost."""

    __tablename__ = "model_calls"
    __table_args__ = (Index("ix_model_calls_at", "at"),)

    id: Mapped[Id]
    at: Mapped[datetime]
    purpose: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    step: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(Text)
    # Our own word for what went wrong. The text of the provider is never stored.
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    cost_cents: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default=text("0"))
    duration_ms: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    correlation_id: Mapped[str | None] = mapped_column(Text)


class TriageNote(Base):
    """One note per alert: what is confirmed, what is not known, and one proposed action."""

    __tablename__ = "triage_notes"
    __table_args__ = (
        one_of("written_by", tr.WrittenBy, "written_by"),
        one_of("status", tr.NoteStatus, "status"),
        one_of("action", tr.ActionKind, "action"),
        one_of("action_state", tr.ActionState, "action_state"),
        CheckConstraint(
            f"outcome IS NULL OR outcome IN ({t.sql_list(tr.Outcome)})", name="outcome"
        ),
    )

    id: Mapped[Id]
    alert_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.alerts.id"), unique=True)
    created_at: Mapped[datetime]
    written_by: Mapped[str] = mapped_column(Text)
    # Why the rules wrote it, when they did: no key, over budget, the model failed.
    floor_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    note: Mapped[dict[str, Any]] = mapped_column(JSONB)
    note_hash: Mapped[str] = mapped_column(Text)
    facts_removed: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    flags: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    steps: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    action: Mapped[str] = mapped_column(Text)
    action_target: Mapped[str | None] = mapped_column(Text)
    action_state: Mapped[str] = mapped_column(Text)
    action_result: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    outcome_detail: Mapped[str | None] = mapped_column(Text)
    outcome_at: Mapped[datetime | None]


class Approval(Base):
    """A person's answer to a proposed action: who, when, what they were shown."""

    __tablename__ = "approvals"
    __table_args__ = (one_of("decision", tr.Decision, "decision"),)

    id: Mapped[Id]
    note_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app.triage_notes.id"), unique=True)
    decision: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[PersonRef]
    decided_at: Mapped[datetime]
    # The hash of the note as it was read. An approval is for that note and no other.
    note_hash: Mapped[str] = mapped_column(Text)
    evidence_shown: Mapped[list[Any]] = mapped_column(JSONB)


class LegacySale(Base):
    """A row of the SQLite file the legacy morning report kept, moved here as it was."""

    __tablename__ = "legacy_sales"

    legacy_rowid: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    event_id: Mapped[str] = mapped_column(Text)
    creator_ref: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    gross_cents: Mapped[int] = mapped_column(BigInteger)
    fee_cents: Mapped[int] = mapped_column(BigInteger)
    net_cents: Mapped[int] = mapped_column(BigInteger)
    # The day the old script filed it under: the local day of the machine it ran on.
    legacy_day: Mapped[date] = mapped_column(Date, index=True)
    loaded_at: Mapped[str] = mapped_column(Text)


class DrillCompletion(Base):
    """A drill that someone did, or that a workflow ran. `person_id` is empty for a workflow."""

    __tablename__ = "drill_completions"
    __table_args__ = (
        CheckConstraint("minutes BETWEEN 1 AND 1440", name="minutes"),
        CheckConstraint("char_length(btrim(note)) >= 10", name="note_says_something"),
    )

    id: Mapped[Id]
    drill: Mapped[str] = mapped_column(Text, index=True)
    person_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("app.people.id"))
    completed_at: Mapped[datetime]
    minutes: Mapped[int] = mapped_column(Integer)
    passed: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    note: Mapped[str] = mapped_column(Text)
