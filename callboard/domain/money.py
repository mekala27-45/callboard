"""Money is integer cents with a currency code. No floats anywhere near an amount."""

from __future__ import annotations

from dataclasses import dataclass

PLATFORM_FEE_BPS = 2000  # the subscription platform keeps 20 percent
CURRENCY = "USD"


@dataclass(frozen=True)
class Money:
    cents: int
    currency: str = CURRENCY

    def __add__(self, other: Money) -> Money:
        if other.currency != self.currency:
            raise ValueError("Amounts in different currencies do not add.")
        return Money(self.cents + other.cents, self.currency)


def share(cents: int, bps: int) -> int:
    """A share in basis points, rounded half away from zero. A refund keeps its sign."""
    if not 0 <= bps <= 10_000:
        raise ValueError("A share is between 0 and 10000 basis points.")
    magnitude = (abs(cents) * bps + 5_000) // 10_000
    return magnitude if cents >= 0 else -magnitude


def platform_fee(gross_cents: int) -> int:
    return share(gross_cents, PLATFORM_FEE_BPS)


def net_of_fee(gross_cents: int) -> int:
    """Gross is what the fan paid. Net is gross less the platform fee."""
    return gross_cents - platform_fee(gross_cents)


def agency_commission(net_cents: int, commission_bps: int) -> int:
    return share(net_cents, commission_bps)


def take_home(net_cents: int, commission_bps: int) -> int:
    """What the creator keeps: net less the agency commission."""
    return net_cents - agency_commission(net_cents, commission_bps)


def format_money(cents: int, currency: str = CURRENCY) -> str:
    if currency != CURRENCY:
        raise ValueError(f"No format for {currency}.")
    sign = "-" if cents < 0 else ""
    dollars, rest = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}"
