"""What really happened, generated one local day at a time from a fixed seed.

A whole day is written at once, including the hours that have not come yet. Every route and
the emitter filter by the simulator clock, so the future stays hidden until its time.
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from callboard.domain.days import day_close, day_range, day_start
from callboard.domain.terms import RevenueType
from callboard.upstream.models import GeneratedDay, SocialDay, TruthClick, TruthPost, TruthRevenue
from callboard.upstream.simulator import Simulator
from callboard.world import WorldAccount, WorldCreator

TIER_SCALE = {1: 0.6, 2: 1.0, 3: 1.6}
TIP_AMOUNTS = (500, 1000, 1000, 1500, 2000, 2500, 5000, 10000)
MESSAGE_AMOUNTS = (300, 500, 500, 800, 1200, 2000, 3500)
POST_AMOUNTS = (500, 800, 1200, 1500, 2500)
CLICKS_PER_DAY = {1: 3.0, 2: 5.0, 3: 8.0}
FOLLOWER_RANGE = {1: (4_000, 20_000), 2: (20_000, 120_000), 3: (120_000, 900_000)}
FORMAT_CODE = {
    "reel": "re",
    "story": "st",
    "video": "vi",
    "post": "po",
    "spotlight": "sp",
    "public_story": "pu",
    "short": "sh",
}
SOCIAL_EPOCH = date(2026, 1, 1)
WAKING_START = timedelta(hours=8)
WAKING_LENGTH = timedelta(hours=15)


def _rng(seed: int, *parts: object) -> random.Random:
    return random.Random("|".join([str(seed), *(str(part) for part in parts)]))


def _count(rng: random.Random, mean: float) -> int:
    return max(0, round(rng.gauss(mean, mean**0.5)))


def _moment(rng: random.Random, day: date) -> datetime:
    start = day_start(day)
    length = (day_close(day) - start).total_seconds()
    # Activity leans toward the evening.
    return start + timedelta(seconds=int(rng.triangular(0, length - 1, length * 0.83)))


def revenue_for_day(seed: int, creator: WorldCreator, day: date) -> list[dict[str, Any]]:
    rng = _rng(seed, "revenue", creator.ref, day)
    scale = TIER_SCALE[creator.tier]
    drafts: list[tuple[str, int]] = []
    drafts += [(RevenueType.NEW_SUBSCRIPTION, creator.price_cents)] * _count(rng, 2.2 * scale)
    drafts += [(RevenueType.RENEWAL, creator.price_cents)] * _count(rng, 5.0 * scale)
    drafts += [(RevenueType.TIP, rng.choice(TIP_AMOUNTS)) for _ in range(_count(rng, 4.0 * scale))]
    drafts += [
        (RevenueType.PAID_MESSAGE, rng.choice(MESSAGE_AMOUNTS))
        for _ in range(_count(rng, 5.0 * scale))
    ]
    drafts += [
        (RevenueType.PAID_POST, rng.choice(POST_AMOUNTS)) for _ in range(_count(rng, 1.5 * scale))
    ]
    if rng.random() < 0.12 * scale:
        drafts.append((RevenueType.REFUND, -creator.price_cents))
    if rng.random() < 0.02:
        drafts.append((RevenueType.CHARGEBACK, -creator.price_cents))
    return [
        {
            "event_id": f"ev_{day:%y%m%d}_{creator.ref[3:]}_{number:03d}",
            "creator_ref": creator.ref,
            "type": str(kind),
            "gross_cents": amount,
            "fan_ref": f"fan_{rng.randrange(16**6):06x}",
            "occurred_at": _moment(rng, day),
            "day": day,
        }
        for number, (kind, amount) in enumerate(drafts, start=1)
    ]


def clicks_for_day(seed: int, creator: WorldCreator, day: date) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for account in creator.accounts:
        rng = _rng(seed, "clicks", account.ref, day)
        mean = CLICKS_PER_DAY[creator.tier] * (1.0 if account.primary else 0.5)
        for number in range(1, _count(rng, mean) + 1):
            rows.append(
                {
                    "event_id": f"ck_{day:%y%m%d}_{account.ref[3:]}_{number:03d}",
                    "link_ref": account.ref,
                    "occurred_at": _moment(rng, day),
                    "day": day,
                }
            )
    return rows


def reliability(seed: int, account: WorldAccount) -> float:
    """How often a planned post really goes out. Most accounts are steady. A few are not."""
    draw = _rng(seed, "reliability", account.ref).random()
    if draw < 0.02:
        return 0.88
    if draw < 0.17:
        return 0.95
    return 0.99


def posts_for_day(seed: int, creator: WorldCreator, day: date) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    waking = day_start(day) + WAKING_START
    for account in creator.accounts:
        rng = _rng(seed, "posts", account.ref, day)
        steady = reliability(seed, account)
        for post_format, per_day in account.plan.items():
            width = WAKING_LENGTH / per_day
            for slot in range(per_day):
                if rng.random() >= steady:
                    continue
                at = waking + width * slot + width * rng.uniform(0.1, 0.9)
                rows.append(
                    {
                        "id": f"po_{day:%y%m%d}_{account.ref[3:]}_{FORMAT_CODE[post_format]}{slot}",
                        "account_ref": account.ref,
                        "format": str(post_format),
                        "published_at": at.replace(microsecond=0),
                    }
                )
    return rows


def social_for_day(seed: int, creator: WorldCreator, day: date) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for account in creator.accounts:
        steady = _rng(seed, "social", account.ref)
        low, high = FOLLOWER_RANGE[creator.tier]
        base = steady.uniform(low, high) * (1.0 if account.primary else 0.3)
        growth = steady.uniform(0.0005, 0.004)
        followers = round(base * (1 + growth) ** (day - SOCIAL_EPOCH).days)
        daily = _rng(seed, "social", account.ref, day)
        views = round(followers * daily.uniform(0.15, 0.6))
        rows.append(
            {
                "account_ref": account.ref,
                "day": day,
                "followers": followers,
                "views": views,
                "likes": round(views * daily.uniform(0.03, 0.09)),
            }
        )
    return rows


def generate_day(db: Session, sim: Simulator, day: date) -> None:
    if db.get(GeneratedDay, day) is not None:
        return
    revenue: list[dict[str, Any]] = []
    clicks: list[dict[str, Any]] = []
    posts: list[dict[str, Any]] = []
    social: list[dict[str, Any]] = []
    for creator in sim.creators:
        if day < creator.start_date:
            continue
        revenue += revenue_for_day(sim.seed, creator, day)
        clicks += clicks_for_day(sim.seed, creator, day)
        posts += posts_for_day(sim.seed, creator, day)
        social += social_for_day(sim.seed, creator, day)
    for table, rows in (
        (TruthRevenue, revenue),
        (TruthClick, clicks),
        (TruthPost, posts),
        (SocialDay, social),
    ):
        if rows:
            db.execute(insert(table), rows)
    db.add(GeneratedDay(day=day))
    db.flush()


def ensure_generated(sim: Simulator, first: date, last: date) -> int:
    """Generate every missing day in the range. One commit per day, so a restart resumes."""
    with sim.sessions() as db:
        done = set(
            db.scalars(select(GeneratedDay.day).where(GeneratedDay.day.between(first, last)))
        )
    written = 0
    for day in day_range(first, last):
        if day in done:
            continue
        with sim.sessions.begin() as db:
            generate_day(db, sim, day)
        written += 1
    return written


def last_generated(db: Session) -> date | None:
    return db.scalar(select(func.max(GeneratedDay.day)))


def as_utc(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
