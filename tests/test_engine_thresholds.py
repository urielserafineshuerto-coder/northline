"""The engine must expose only certain, fee/buffer-adjusted 1% opportunities."""

from decimal import Decimal

from northline import engine as engine_module
from northline.engine import Engine
from northline.orderbook import PriceLevel, OrderBook
from northline.ranking import Opportunity


def _opportunity(*, edge_bps, profit, verified=True, confidence=Decimal("1.0"), name="x"):
    return Opportunity(
        opportunity_id=name,
        strategy="TEST",
        market_ids=(1,),
        legs=(),
        gross_cost=Decimal("10"),
        guaranteed_profit=Decimal(str(profit)),
        net_edge_bps=Decimal(str(edge_bps)),
        settlement_confidence=confidence,
        verified=verified,
        status="verified" if verified else "rejected",
    )


def test_engine_returns_only_verified_candidates_at_or_above_one_percent(monkeypatch):
    candidates = [
        _opportunity(edge_bps=100, profit="0.05", name="boundary-pass"),
        _opportunity(edge_bps="99.99", profit="1", name="below-roi"),
        _opportunity(edge_bps=500, profit="0.049", name="below-dollar-floor"),
        _opportunity(edge_bps=500, profit="2", verified=False, name="unverified"),
        _opportunity(edge_bps=500, profit="2", confidence=Decimal("0.99"), name="uncertain"),
    ]
    monkeypatch.setitem(engine_module.STRATEGIES, "TEST", lambda books, **kwargs: candidates)
    # Current timestamp keeps normal freshness validation active.
    import time
    book = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.40"), Decimal("100")),),
        asks=(PriceLevel(Decimal("0.41"), Decimal("100")),),
        timestamp_ms=int(time.time() * 1000),
    )
    result = Engine().scan_once({1: book}, strategies=["TEST"])
    assert [item.opportunity_id for item in result.opportunities] == ["boundary-pass"]


def test_engine_refuses_a_threshold_below_one_percent():
    import pytest

    with pytest.raises(ValueError, match="at least 100"):
        Engine(min_edge_bps=Decimal("99"))


def test_live_market_without_documented_fee_is_not_declared_profitable(monkeypatch):
    candidate = _opportunity(edge_bps=500, profit="1", name="unknown-fee")
    monkeypatch.setitem(engine_module.STRATEGIES, "TEST", lambda books, **kwargs: [candidate])
    import time
    from northline.canonical import CanonicalMarket
    book = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.40"), Decimal("100")),),
        asks=(PriceLevel(Decimal("0.41"), Decimal("100")),),
        timestamp_ms=int(time.time() * 1000),
    )
    market = CanonicalMarket(market_id=1, underlying="BNB")
    result = Engine().scan_once({1: book}, markets={1: market}, strategies=["TEST"])
    assert result.opportunities == []


def test_engine_passes_market_fee_and_execution_buffers_to_strategy(monkeypatch):
    seen = {}
    def capture(books, **kwargs):
        seen.update(kwargs)
        return []
    monkeypatch.setitem(engine_module.STRATEGIES, "TEST", capture)
    import time
    book = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.40"), Decimal("100")),),
        asks=(PriceLevel(Decimal("0.41"), Decimal("100")),),
        timestamp_ms=int(time.time() * 1000),
    )
    from northline.canonical import CanonicalMarket
    market = CanonicalMarket(market_id=1, underlying="BNB", fee_rate_bps=Decimal("200"))
    Engine().scan_once({1: book}, markets={1: market}, strategies=["TEST"])
    assert seen["min_edge_bps"] == Decimal("100")
    assert seen["slippage_buffer_bps"] == Decimal("10")
    assert seen["safety_buffer"] == Decimal("0.02")
    assert seen["market_fee_bps"] == {1: Decimal("200")}
