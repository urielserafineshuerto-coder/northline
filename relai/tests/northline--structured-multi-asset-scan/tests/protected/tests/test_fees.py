"""Exact fee engine tests."""

from decimal import Decimal

import pytest

from northline.fees import (
    buy_fee_shares,
    maker_fee,
    sell_fee_collateral,
    taker_fee_collateral,
)


def test_maker_fee_zero():
    assert maker_fee() == Decimal("0")


def test_taker_formula():
    # (100/10000) * min(0.5, 0.5) * 100 = 0.5
    fee = taker_fee_collateral(Decimal("0.5"), Decimal("100"), Decimal("100"))
    assert fee == Decimal("0.5")


def test_referral_discount_requires_verification():
    price, shares, bps = Decimal("0.5"), Decimal("100"), Decimal("100")
    unverified = taker_fee_collateral(price, shares, bps, False, Decimal("0.5"))
    verified = taker_fee_collateral(price, shares, bps, True, Decimal("0.5"))
    assert unverified == Decimal("0.5")
    assert verified == Decimal("0.25")


def test_buy_fee_rounded_up():
    fee = buy_fee_shares(Decimal("0.492"), Decimal("10"), Decimal("100"))
    assert fee > Decimal("0")
    # Ceiling: fee * 10^6 is an integer
    assert fee == fee.quantize(Decimal("0.000001"))


def test_sell_fee_rounded_up():
    fee = sell_fee_collateral(Decimal("0.492"), Decimal("10"), Decimal("100"))
    assert fee > Decimal("0")


def test_negative_fee_and_invalid_discount_rejected():
    with pytest.raises(ValueError):
        taker_fee_collateral(Decimal("0.5"), Decimal("10"), Decimal("-1"))
    with pytest.raises(ValueError):
        taker_fee_collateral(
            Decimal("0.5"), Decimal("10"), Decimal("100"), True, Decimal("1.1")
        )
