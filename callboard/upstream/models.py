"""The simulator's own tables. They hold what really happened. The console never reads them."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Identity, Index, Integer, MetaData, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "upstream"


class SimBase(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)
    type_annotation_map = {
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        datetime: DateTime(timezone=True),
    }


class SimState(SimBase):
    __tablename__ = "sim_state"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict[str, Any]]


class GeneratedDay(SimBase):
    __tablename__ = "generated_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)


class SocialDay(SimBase):
    __tablename__ = "social_days"

    account_ref: Mapped[str] = mapped_column(Text, primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    followers: Mapped[int] = mapped_column(BigInteger)
    views: Mapped[int] = mapped_column(BigInteger)
    likes: Mapped[int] = mapped_column(BigInteger)


class TruthPost(SimBase):
    __tablename__ = "posts"
    __table_args__ = (Index("ix_upstream_posts_account", "account_ref", "published_at", "id"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    account_ref: Mapped[str] = mapped_column(Text)
    format: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime]


class TruthRevenue(SimBase):
    __tablename__ = "revenue_events"
    __table_args__ = (
        Index("ix_upstream_revenue_day", "day"),
        Index("ix_upstream_revenue_occurred_at", "occurred_at"),
    )

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    creator_ref: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    gross_cents: Mapped[int] = mapped_column(BigInteger)
    fan_ref: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime]
    day: Mapped[date] = mapped_column(Date)


class TruthClick(SimBase):
    __tablename__ = "link_clicks"
    __table_args__ = (
        Index("ix_upstream_clicks_link_day", "link_ref", "day"),
        Index("ix_upstream_clicks_occurred_at", "occurred_at"),
    )

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    link_ref: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime]
    day: Mapped[date] = mapped_column(Date)


class Delivery(SimBase):
    """The outbox. A webhook is at least once: it stays here until the console says 2xx."""

    __tablename__ = "deliveries"
    __table_args__ = (Index("ix_upstream_deliveries_due", "status", "due_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    delivery_id: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    shape: Mapped[str] = mapped_column(Text)
    events: Mapped[list[Any]]
    due_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_status: Mapped[int | None] = mapped_column(Integer)
    sent_at: Mapped[datetime | None]


class Token(SimBase):
    __tablename__ = "tokens"

    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    integration: Mapped[str] = mapped_column(Text, index=True)
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Fault(SimBase):
    __tablename__ = "faults"
    __table_args__ = (Index("ix_upstream_faults_window", "integration", "starts_at", "ends_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    integration: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    strength: Mapped[int] = mapped_column(Integer)
    params: Mapped[dict[str, Any]]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    cleared_at: Mapped[datetime | None]
    created_by: Mapped[str] = mapped_column(Text)


class StatementPublication(SimBase):
    """When the statement for a day becomes available. A late statement moves this."""

    __tablename__ = "statement_publications"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    publish_at: Mapped[datetime]


class LostEvent(SimBase):
    """An event the vendor can no longer redeliver. It is still in the truth and the statement."""

    __tablename__ = "lost_events"

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
