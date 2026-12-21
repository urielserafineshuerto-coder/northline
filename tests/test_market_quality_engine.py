"""Market-quality engine tests: no arbitrage, profit, or directional output."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import time

import pytest

from northline.canonical import CanonicalMarket
from northline.engine import Engine
from northline.orderbook import OrderBook, PriceLevel


def _market(market_id=1, *, underlying="BNB"):
    return CanonicalMarket(
        market_id=market_id,
        title=f"Market {market_id}",
        underlying=underlying,
        category_slug="crypto",
        fee_rate_bps=Decimal("125"),
    )


def _book(market_id=1, *, bid="0.40", ask="0.41", shares="500", timestamp_ms=None):
    return OrderBook(
        market_id=market_id,
        bids=(PriceLevel(Decimal(bid), Decimal(shares)),),
        asks=(PriceLevel(Decimal(ask), Decimal(shares)),),
        timestamp_ms=timestamp_ms or int(time.time() * 1000),
    )


def test_engine_ranks_quality_without_directional_or_profit_claims():
    engine = Engine()
    result = engine.scan_once(
        {1: _book(1), 2: _book(2, bid="0.40", ask="0.49", shares="10")},
        {1: _market(1), 2: _market(2, underlying="ETH")},
    )

    assert len(result.signals) == 2
    assert result.signals[0].market_id == 1
    assert result.signals[0].quality_score > result.signals[1].quality_score
    payload = result.signals[0].as_dict()
    assert payload["directional_recommendation"] is None
    assert "profit_estimate" not in payload
    assert "guaranteed_profit" not in payload
    assert payload["quality_tier"] in {"high_quality", "watch", "low_quality"}


def test_engine_excludes_stale_books_and_surfaces_integrity_alert():
    stale = _book(timestamp_ms=1)
    result = Engine().scan_once({1: stale}, {1: _market()})

    assert result.signals == []
    assert any(alert.kind == "stale" for alert in result.alerts)


def test_engine_keeps_below_criteria_market_with_explicit_failure_reasons():
    result = Engine(max_spread=Decimal("0.05"), min_balanced_depth_usd=Decimal("100")).scan_once(
        {1: _book(bid="0.30", ask="0.50", shares="100")},
        {1: _market()},
    )

    assert len(result.signals) == 1
    assert result.signals[0].meets_quality_criteria is False
    assert set(result.signals[0].criteria_failures) == {
        "spread_above_maximum",
        "two_sided_depth_below_minimum",
    }


def test_engine_excludes_missing_or_mismatched_structured_market_metadata():
    missing = Engine().scan_once({1: _book()})
    mismatch = Engine().scan_once({1: _book()}, {1: _market(2)})

    assert missing.signals == []
    assert any(alert.kind == "market_unknown" for alert in missing.alerts)
    assert mismatch.signals == []
    assert any(alert.kind == "market_id_mismatch" for alert in mismatch.alerts)


def test_engine_excludes_unclassified_assets():
    result = Engine().scan_once({1: _book()}, {1: _market(underlying="")})

    assert result.signals == []
    assert any(alert.kind == "asset_unclassified" for alert in result.alerts)


def test_engine_flags_crossed_books_without_signals():
    crossed = _book(bid="0.60", ask="0.55")
    result = Engine().scan_once({1: crossed}, {1: _market()})

    assert result.signals == []
    assert any(alert.kind == "crossed" for alert in result.alerts)


def test_quality_engine_thresholds_must_be_positive():
    with pytest.raises(ValueError):
        Engine(max_staleness_ms=0)
    with pytest.raises(ValueError):
        Engine(depth_levels=0)
    with pytest.raises(ValueError):
        Engine(target_depth_usd=Decimal("0"))
    with pytest.raises(ValueError):
        Engine(target_spread=Decimal("-0.1"))


def test_scan_async_does_not_block_the_callers_event_loop():
    engine = Engine()
    original = engine.scan_once

    def slow_scan(*args, **kwargs):
        time.sleep(0.05)
        return original(*args, **kwargs)

    engine.scan_once = slow_scan  # type: ignore[method-assign]

    async def run_probe():
        task = asyncio.create_task(engine.scan_async({}, {}))
        await asyncio.sleep(0.005)
        was_pending = not task.done()
        await task
        return was_pending

    assert asyncio.run(run_probe())


def test_crossed_book_raises_exactly_one_alert():
    result = Engine().scan_once({1: _book(bid="0.60", ask="0.55")}, {1: _market()})
    assert [alert.kind for alert in result.alerts if alert.market_id == 1] == ["crossed"]
