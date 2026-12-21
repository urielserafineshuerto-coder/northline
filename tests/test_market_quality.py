"""Market-quality score tests, explicitly non-directional."""

from decimal import Decimal

import pytest

from northline.canonical import CanonicalMarket
from northline.market_quality import build_market_quality_signal
from northline.orderbook import OrderBook, PriceLevel


def market(mid=1):
    return CanonicalMarket(market_id=mid, title="Display title only", underlying="BNB")


def book(mid=1, *, bid="0.40", ask="0.41", bid_size="500", ask_size="500", timestamp=1000):
    return OrderBook(
        market_id=mid,
        bids=(PriceLevel(Decimal(bid), Decimal(bid_size)),),
        asks=(PriceLevel(Decimal(ask), Decimal(ask_size)),),
        timestamp_ms=timestamp,
    )


def test_quality_score_rewards_tight_two_sided_fresh_books():
    signal = build_market_quality_signal(market(), book(), now_ms=1000)

    assert signal.quality_score == Decimal("96.00")
    assert signal.quality_tier == "high_quality"
    assert signal.spread == Decimal("0.01")
    assert signal.spread_bps == Decimal("100.00")
    assert signal.bid_depth_usd == Decimal("200.00")
    assert signal.ask_depth_usd == Decimal("205.00")
    assert "tight_spread" in signal.reasons
    assert "fresh_snapshot" in signal.reasons


def test_depth_score_is_limited_by_thinner_side_and_direction_is_never_emitted():
    signal = build_market_quality_signal(
        market(), book(bid_size="1000", ask_size="1"), now_ms=1000
    )
    payload = signal.as_dict()

    assert signal.balanced_depth_usd == Decimal("0.41")
    assert payload["directional_recommendation"] is None
    assert "profit_estimate" not in payload
    assert "side" not in payload
    assert "depth_imbalance" not in payload
    assert "guaranteed_profit" not in payload


def test_one_sided_book_has_no_spread_or_balanced_depth():
    one_sided = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.4"), Decimal("100")),),
        asks=(),
        timestamp_ms=1000,
    )
    signal = build_market_quality_signal(market(), one_sided, now_ms=1000)

    assert signal.spread is None
    assert signal.balanced_depth_usd == 0
    assert signal.quality_score < Decimal("50")
    assert "two_sided_quote_missing" in signal.reasons


def test_score_rejects_wrong_market_and_invalid_thresholds():
    with pytest.raises(ValueError, match="IDs must match"):
        build_market_quality_signal(market(2), book(1), now_ms=1000)
    with pytest.raises(ValueError, match="positive"):
        build_market_quality_signal(market(), book(), now_ms=1000, depth_levels=0)


def test_quality_criteria_are_independent_and_failed_markets_remain_descriptive():
    signal = build_market_quality_signal(
        market(),
        book(bid="0.30", ask="0.50", bid_size="100", ask_size="100"),
        now_ms=1000,
        max_spread=Decimal("0.10"),
        min_balanced_depth_usd=Decimal("20"),
    )

    assert signal.quality_score >= 0
    assert signal.meets_quality_criteria is False
    assert signal.criteria_failures == ("spread_above_maximum",)
    assert signal.spread == Decimal("0.20")
    assert signal.balanced_depth_usd == Decimal("30.00")

    thin_signal = build_market_quality_signal(
        market(),
        book(bid_size="100", ask_size="100"),
        now_ms=1000,
        max_spread=Decimal("0.10"),
        min_balanced_depth_usd=Decimal("100"),
    )
    assert thin_signal.criteria_failures == ("two_sided_depth_below_minimum",)


def test_quality_criteria_reject_one_sided_or_stale_snapshots():
    one_sided = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.4"), Decimal("100")),),
        asks=(),
        timestamp_ms=1000,
    )
    signal = build_market_quality_signal(
        market(), one_sided, now_ms=4000, max_staleness_ms=2500
    )

    assert signal.meets_quality_criteria is False
    assert signal.criteria_failures == (
        "missing_two_sided_quote",
        "two_sided_depth_below_minimum",
        "book_stale",
    )


def test_quality_criteria_thresholds_must_be_finite_and_positive():
    with pytest.raises(ValueError, match="max_spread"):
        build_market_quality_signal(
            market(), book(), now_ms=1000, max_spread=Decimal("NaN")
        )
    with pytest.raises(ValueError, match="min_balanced_depth_usd"):
        build_market_quality_signal(
            market(), book(), now_ms=1000, min_balanced_depth_usd=Decimal("0")
        )


def test_score_components_sum_to_quality_score():
    signal = build_market_quality_signal(market(), book(), now_ms=1000)
    parts = signal.as_dict()["score_components"]
    total = sum(Decimal(value) for value in parts.values())
    assert abs(total - signal.quality_score) <= Decimal("0.02")


def test_crossed_book_never_meets_quality_criteria():
    signal = build_market_quality_signal(market(), book(bid="0.60", ask="0.50"), now_ms=1000)
    assert signal.meets_quality_criteria is False
    assert "crossed_book" in signal.criteria_failures
    assert "tight_spread" not in signal.reasons
