"""Worst-case scenario proof tests."""

from decimal import Decimal

from northline.scenarios import Leg, evaluate_bundle, evaluate_legs


def test_yes_no_bundle_guaranteed():
    legs = [
        Leg(1, "YES", Decimal("10"), Decimal("4.00")),
        Leg(1, "NO", Decimal("10"), Decimal("5.00")),
    ]
    result = evaluate_legs(legs)
    # Payout 10 either way; cost 9 -> guaranteed +1
    assert result.guaranteed_profit == Decimal("1")
    assert result.verified is True


def test_no_double_count_buy_fees():
    # net_shares already deducts BUY fees; payout must use net_shares.
    legs = [
        Leg(1, "YES", Decimal("9.9"), Decimal("4.00")),
        Leg(1, "NO", Decimal("9.9"), Decimal("5.00")),
    ]
    result = evaluate_legs(legs)
    assert result.guaranteed_profit == Decimal("0.9")


def test_buffers_reduce_guarantee():
    legs = [
        Leg(1, "YES", Decimal("10"), Decimal("4.00")),
        Leg(1, "NO", Decimal("10"), Decimal("5.00")),
    ]
    result = evaluate_bundle(legs, slippage_buffer=Decimal("0.5"), safety_buffer=Decimal("0.6"))
    assert result.guaranteed_profit == Decimal("-0.1")
    assert result.verified is False


def test_uncertain_confidence_never_verified():
    legs = [
        Leg(1, "YES", Decimal("10"), Decimal("4.00")),
        Leg(1, "NO", Decimal("10"), Decimal("5.00")),
    ]
    result = evaluate_legs(legs, settlement_confidence=Decimal("0.9"))
    assert result.verified is False
