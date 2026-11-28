"""The fictional agency, as data.

The console seed and the simulator seed both read this file. That is how the two sides agree
on references without either one reading the other's tables. Every name is invented, every
niche is safe for work, and every handle ends in _demo.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from callboard.domain.terms import PRIMARY_PLAN, SECOND_PLAN, Platform, PostFormat

AGENCY_NAME = "Kestrel Lane Creators"
HISTORY_DAYS = 90
DEMO_NOTICE = "Demo data. Fictional agency."


@dataclass(frozen=True)
class WorldAccount:
    ref: str
    platform: Platform
    handle: str
    primary: bool
    plan: Mapping[PostFormat, int]


@dataclass(frozen=True)
class WorldCreator:
    ref: str
    display_name: str
    niche: str
    timezone: str
    sandbox: bool
    tier: int  # 1 small, 2 middle, 3 large. Drives volumes in the simulator.
    price_cents: int
    commission_bps: int
    start_date: date
    accounts: tuple[WorldAccount, ...]


# name, niche, time zone, tier, subscription price, commission, days since start, platform not used
_ROSTER: tuple[tuple[str, str, str, int, int, int, int, Platform | None], ...] = (
    ("Mara Ellison", "fitness", "America/New_York", 3, 1499, 3500, 610, None),
    ("Tobias Wren", "cooking", "America/Chicago", 2, 999, 3000, 540, None),
    ("Odessa Park", "travel", "America/Los_Angeles", 3, 1999, 4000, 480, None),
    ("Linus Achterberg", "music", "Europe/London", 1, 799, 3000, 400, None),
    ("Priya Vance", "gaming", "America/New_York", 2, 1299, 3500, 365, None),
    ("Calder Finch", "comedy", "America/Chicago", 2, 999, 3000, 330, None),
    ("Noor Halloway", "beauty", "America/Los_Angeles", 3, 2499, 4000, 300, None),
    ("Jonah Tindle", "home", "America/New_York", 1, 799, 2500, 280, None),
    ("Sable Okafor", "fitness", "America/New_York", 2, 1499, 3500, 260, None),
    ("Wren Castellan", "cooking", "Europe/London", 1, 999, 3000, 240, None),
    ("Idris Maren", "travel", "America/Chicago", 2, 1299, 3500, 220, None),
    ("Petra Lindqvist", "music", "America/New_York", 3, 1999, 4000, 200, None),
    ("Dax Marlowe", "gaming", "America/Los_Angeles", 2, 999, 3000, 190, Platform.SNAPCHAT),
    ("Greta Sandoval", "comedy", "America/New_York", 1, 799, 2500, 180, Platform.SNAPCHAT),
    ("Yuki Bellamy", "beauty", "America/Chicago", 2, 1499, 3500, 170, Platform.SNAPCHAT),
    ("Rowan Pike", "home", "America/New_York", 1, 999, 3000, 160, Platform.SNAPCHAT),
    ("Leona Draper", "fitness", "America/Los_Angeles", 2, 1299, 3500, 150, Platform.SNAPCHAT),
    ("Felix Arbor", "cooking", "America/New_York", 1, 799, 2500, 140, Platform.SNAPCHAT),
    ("Imani Crest", "travel", "Europe/London", 2, 1499, 3500, 60, Platform.SNAPCHAT),
    ("Hollis Vega", "music", "America/Chicago", 1, 999, 3000, 45, Platform.YOUTUBE),
    ("Juniper Sandbox", "gaming", "America/New_York", 1, 999, 3000, 120, Platform.SNAPCHAT),
    ("Kestrel Sandbox", "home", "America/New_York", 1, 999, 3000, 120, Platform.SNAPCHAT),
)
SANDBOX_NAMES = frozenset({"Juniper Sandbox", "Kestrel Sandbox"})


def build_world(anchor: date) -> tuple[WorldCreator, ...]:
    """The roster as of `anchor`, the local day the system was first started."""
    creators: list[WorldCreator] = []
    account_number = 0
    for index, row in enumerate(_ROSTER, start=1):
        name, niche, timezone, tier, price, commission, days_ago, unused = row
        first, last = name.lower().split()
        accounts: list[WorldAccount] = []
        for platform in Platform:
            if platform is unused:
                continue
            for primary in (True, False):
                account_number += 1
                handle = f"{first}{last}_demo" if primary else f"{first}.{niche}_demo"
                plan = PRIMARY_PLAN[platform] if primary else SECOND_PLAN[platform]
                accounts.append(
                    WorldAccount(
                        ref=f"ac_{account_number:03d}",
                        platform=platform,
                        handle=handle,
                        primary=primary,
                        plan=dict(plan),
                    )
                )
        creators.append(
            WorldCreator(
                ref=f"cr_{index:03d}",
                display_name=name,
                niche=niche,
                timezone=timezone,
                sandbox=name in SANDBOX_NAMES,
                tier=tier,
                price_cents=price,
                commission_bps=commission,
                start_date=anchor - timedelta(days=days_ago),
                accounts=tuple(accounts),
            )
        )
    return tuple(creators)


def history_start(anchor: date, days: int = HISTORY_DAYS) -> date:
    return anchor - timedelta(days=days)


def client_secret_for(machine_token: str, kind: str) -> str:
    """The simulated vendors issue client credentials by this rule.

    A real vendor would hand the secret over once in its own console. Deriving it keeps the
    demo to the secrets the host already holds.
    """
    return hmac.new(
        machine_token.encode(), f"upstream-client:{kind}".encode(), hashlib.sha256
    ).hexdigest()
