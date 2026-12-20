from decimal import Decimal

import pytest

from northline.risk import RiskManager


def make_risk() -> RiskManager:
    return RiskManager(
        total_capital=Decimal("300"),
        max_per_opportunity=Decimal("100"),
        max_per_market=Decimal("150"),
        max_concurrent_exposure=Decimal("250"),
        max_unhedged_exposure=Decimal("25"),
        daily_loss_limit=Decimal("15"),
        max_drawdown_pct=Decimal("0.10"),
    )


def test_unhedged_limit_is_enforced_using_decimal():
    risk = make_risk()
    assert risk.check(
        Decimal("50"), (123,), unhedged_cost=Decimal("25")
    ) == (True, "ok")
    allowed, reason = risk.check(
        Decimal("50"), (123,), unhedged_cost=Decimal("25.01")
    )
    assert not allowed
    assert reason == "Unhedged exposure cap exceeded"


def test_invalid_market_ids_fail_closed():
    risk = make_risk()
    assert not risk.check(Decimal("1"), ())[0]
    assert not risk.check(Decimal("1"), (0,))[0]
    assert not risk.check(Decimal("1"), (True,))[0]


def test_manual_kill_switch_latches_and_blocks_new_risk():
    risk = make_risk()
    risk.engage_kill_switch("Operator stop")
    assert risk.kill_switch
    assert risk.kill_switch_reason == "Operator stop"
    assert risk.check(Decimal("1"), (123,)) == (False, "Kill switch engaged")
    with pytest.raises(ValueError, match="Kill switch engaged"):
        risk.record_fill(Decimal("1"), (123,), Decimal("0"))


def test_fill_cannot_bypass_risk_caps():
    risk = make_risk()
    with pytest.raises(ValueError, match="per-opportunity cap"):
        risk.record_fill(Decimal("101"), (123,), Decimal("1"))
    assert risk.exposure == Decimal("0")


def test_loss_trip_engages_latched_kill_switch_with_reason():
    risk = make_risk()
    risk.record_fill(Decimal("10"), (123,), Decimal("-15"))
    assert risk.kill_switch
    assert risk.kill_switch_reason == "Daily loss limit reached"
    assert risk.check(Decimal("1"), (123,)) == (False, "Kill switch engaged")
