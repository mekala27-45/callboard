from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from callboard.db import models as m
from callboard.domain.days import local_day
from callboard.upstream.models import SocialDay, TruthClick, TruthPost, TruthRevenue
from tests.support import Stack

pytestmark = pytest.mark.integration


def test_the_first_load_brings_the_history_in_through_the_connectors(stack: Stack) -> None:
    stack.settle()
    today = local_day(stack.clock.now())
    first = today - timedelta(days=3)
    with stack.sim.sessions() as truth, stack.ctx.sessions() as db:
        sold = truth.scalar(
            select(func.count()).select_from(TruthRevenue).where(TruthRevenue.day < today)
        )
        clicked = truth.scalar(
            select(func.count()).select_from(TruthClick).where(TruthClick.day < today)
        )
        posted = truth.scalar(
            select(func.count())
            .select_from(TruthPost)
            .where(TruthPost.published_at <= stack.clock.now())
        )
        snapshots = truth.scalar(
            select(func.count()).select_from(SocialDay).where(SocialDay.day < today)
        )
        assert db.scalar(select(func.count()).select_from(m.RevenueEvent)) == sold
        assert db.scalar(select(func.count()).select_from(m.LinkClick)) == clicked
        assert db.scalar(select(func.count()).select_from(m.Post)) == posted
        assert db.scalar(select(func.count()).select_from(m.SocialSnapshot)) == snapshots
        statuses = db.execute(
            text(
                "SELECT kind, status, count(*) FROM app.figure_cells(:first, :last) "
                "GROUP BY kind, status ORDER BY kind, status"
            ),
            {"first": first, "last": today - timedelta(days=1)},
        ).all()
        # History was loaded on purpose, so nothing in it counts as a break or a restatement.
        assert db.scalar(select(func.count()).select_from(m.ReconciliationBreak)) == 0
        restated = (
            select(func.count())
            .select_from(m.FigureCell)
            .where(m.FigureCell.restated_at.is_not(None))
        )
        assert db.scalar(restated) == 0
    assert {(kind, status) for kind, status, _count in statuses} == {
        ("revenue", "verified"),
        ("clicks", "verified"),
        ("social", "verified"),
    }
