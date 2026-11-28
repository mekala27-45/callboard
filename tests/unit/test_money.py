from __future__ import annotations

import pytest

from callboard.domain.money import (
    Money,
    agency_commission,
    format_money,
    net_of_fee,
    platform_fee,
    share,
    take_home,
)
from callboard.upstream.statement import vendor_fee


@pytest.mark.parametrize(
    ("gross", "fee", "net"),
    [
        (1000, 200, 800),
        (999, 200, 799),  # 199.8 rounds up
        (1499, 300, 1199),  # 299.8 rounds up
        (2, 0, 2),  # 0.4 rounds down
        (3, 1, 2),  # 0.6 rounds up
        (-999, -200, -799),  # a refund gives the fee back, sign and all
        (0, 0, 0),
    ],
)
def test_net_is_gross_less_a_twenty_percent_fee(gross: int, fee: int, net: int) -> None:
    assert platform_fee(gross) == fee
    assert net_of_fee(gross) == net
    assert platform_fee(gross) + net_of_fee(gross) == gross


def test_take_home_is_net_less_the_agency_commission() -> None:
    net = net_of_fee(10_000)
    assert net == 8_000
    assert agency_commission(net, 3_500) == 2_800
    assert take_home(net, 3_500) == 5_200
    assert agency_commission(net, 3_500) + take_home(net, 3_500) == net


def test_a_half_cent_rounds_away_from_zero_in_both_directions() -> None:
    assert share(25, 2_000) == 5
    assert share(-25, 2_000) == -5
    assert share(2, 2_500) == 1  # exactly half a cent
    assert share(-2, 2_500) == -1


def test_a_share_outside_zero_to_one_hundred_percent_is_refused() -> None:
    with pytest.raises(ValueError):
        share(100, 10_001)
    with pytest.raises(ValueError):
        share(100, -1)


def test_the_console_and_the_vendor_agree_on_the_fee_for_every_amount_in_use() -> None:
    # Two implementations on purpose. If they ever disagree, net stops reconciling.
    for cents in (*range(-3_000, 3_001), 9_999, 10_000, 250_000, -250_000):
        assert platform_fee(cents) == vendor_fee(cents)


def test_money_keeps_its_currency() -> None:
    assert Money(500) + Money(250) == Money(750, "USD")
    with pytest.raises(ValueError):
        Money(500) + Money(250, "EUR")


@pytest.mark.parametrize(
    ("cents", "text"),
    [(0, "$0.00"), (5, "$0.05"), (123456, "$1,234.56"), (-1200, "-$12.00")],
)
def test_money_is_formatted_from_cents(cents: int, text: str) -> None:
    assert format_money(cents) == text
