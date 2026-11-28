from __future__ import annotations

from collections import Counter
from datetime import date

from callboard.domain.terms import PRIMARY_PLAN, Platform, PostFormat
from callboard.world import HISTORY_DAYS, build_world, client_secret_for, history_start

ANCHOR = date(2026, 11, 14)
SAFE_NICHES = {"fitness", "cooking", "travel", "music", "gaming", "comedy", "beauty", "home"}


def test_the_agency_has_twenty_live_creators_and_two_sandbox_creators() -> None:
    world = build_world(ANCHOR)
    assert sum(1 for c in world if not c.sandbox) == 20
    assert sum(1 for c in world if c.sandbox) == 2


def test_there_are_two_hundred_accounts_two_per_platform() -> None:
    world = build_world(ANCHOR)
    accounts = [account for creator in world for account in creator.accounts]
    assert len(accounts) == 200
    for creator in world:
        per_platform = Counter(account.platform for account in creator.accounts)
        assert set(per_platform.values()) == {2}
        assert len(per_platform) in (4, 5)


def test_every_reference_is_unique_and_every_handle_ends_in_demo() -> None:
    world = build_world(ANCHOR)
    accounts = [account for creator in world for account in creator.accounts]
    assert len({creator.ref for creator in world}) == len(world)
    assert len({account.ref for account in accounts}) == len(accounts)
    assert len({(account.platform, account.handle) for account in accounts}) == len(accounts)
    assert all(account.handle.endswith("_demo") for account in accounts)


def test_every_niche_is_from_the_safe_list() -> None:
    assert {creator.niche for creator in build_world(ANCHOR)} <= SAFE_NICHES


def test_a_primary_account_carries_the_stated_plan() -> None:
    assert PRIMARY_PLAN[Platform.INSTAGRAM] == {PostFormat.REEL: 2, PostFormat.STORY: 3}
    assert PRIMARY_PLAN[Platform.SNAPCHAT] == {
        PostFormat.SPOTLIGHT: 2,
        PostFormat.STORY: 10,
        PostFormat.PUBLIC_STORY: 1,
    }
    creator = build_world(ANCHOR)[0]
    primary = next(a for a in creator.accounts if a.platform is Platform.TIKTOK and a.primary)
    second = next(a for a in creator.accounts if a.platform is Platform.TIKTOK and not a.primary)
    assert primary.plan == {PostFormat.VIDEO: 3}
    assert sum(second.plan.values()) < sum(primary.plan.values())


def test_the_world_is_the_same_every_time_it_is_built() -> None:
    assert build_world(ANCHOR) == build_world(ANCHOR)
    assert (ANCHOR - history_start(ANCHOR)).days == HISTORY_DAYS


def test_client_secrets_differ_by_integration_and_by_host_secret() -> None:
    assert client_secret_for("a", "instagram") != client_secret_for("a", "tiktok")
    assert client_secret_for("a", "instagram") != client_secret_for("b", "instagram")
    assert client_secret_for("a", "instagram") == client_secret_for("a", "instagram")
