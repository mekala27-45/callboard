"""What happens when one of the host secrets is changed after the first start."""

from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import select, update

from callboard.context import Context
from callboard.db import models as m
from callboard.db.seed import reseal_vendor_credentials
from callboard.ingest.vendor import NeedsReconnect, Vendor
from tests.support import Stack

pytestmark = pytest.mark.integration


def youtube(ctx: Context) -> m.Integration:
    with ctx.sessions() as db:
        return db.scalars(select(m.Integration).where(m.Integration.kind == "youtube")).one()


def test_a_changed_secret_key_asks_for_a_reconnect_and_the_next_boot_heals_it(
    stack: Stack,
) -> None:
    stack.settle()
    assert youtube(stack.ctx).token_cipher is not None
    rotated = replace(
        stack.ctx, settings=replace(stack.ctx.settings, secret_key="a different key entirely")
    )
    # Nothing that was sealed with the old key can be opened. That is a state with a name
    # and a way out, not a crash that kills the job five times.
    with pytest.raises(NeedsReconnect):
        Vendor(rotated, "youtube").get("/health")
    broken = youtube(rotated)
    assert broken.state == "needs_reconnect" and broken.token_cipher is None
    assert broken.last_error is not None and "SECRET_KEY" in broken.last_error

    with rotated.sessions.begin() as db:  # what boot does on every start
        assert reseal_vendor_credentials(db, rotated.settings) == 7
        assert reseal_vendor_credentials(db, rotated.settings) == 0
    Vendor(rotated, "youtube").reconnect()  # what a person does from the runbook
    assert youtube(rotated).state == "ok"
    assert Vendor(rotated, "tiktok").get("/health").status_code == 200  # never went down


def test_a_changed_machine_token_is_healed_the_same_way(stack: Stack) -> None:
    stack.settle()
    settings = replace(stack.ctx.settings, machine_token="another machine token")
    rotated = replace(stack.ctx, settings=settings)
    stack.sim.settings = settings  # the vendors now expect secrets derived from the new value
    with rotated.sessions.begin() as db:
        db.execute(update(m.Integration).values(token_expires_at=None))  # no token to lean on
    with pytest.raises(NeedsReconnect):
        Vendor(rotated, "youtube").get("/health")
    assert youtube(rotated).last_error == "The vendor refused the stored credentials."

    with rotated.sessions.begin() as db:
        assert reseal_vendor_credentials(db, settings) == 7
    Vendor(rotated, "youtube").reconnect()
    assert youtube(rotated).state == "ok"
