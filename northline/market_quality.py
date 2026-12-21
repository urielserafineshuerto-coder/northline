"""Non-directional market-quality signals from a single order-book snapshot.

These signals describe spread, visible depth, and freshness. They do not
estimate fair value, predict outcomes, or recommend buying or selling.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from northline.canonical import CanonicalMarket
from northline.orderbook import OrderBook

ZERO = Decimal("0")
ONE = Decimal("1")
BPS = Decimal("10000")


@dataclass(frozen=True)
class MarketQualitySignal:
    signal_id: str
    market_id: int
    title: str
    underlying: str
    category_slug: str
    quality_score: Decimal
    quality_tier: str
    best_bid: Decimal | None
    best_ask: Decimal | None
    spread: Decimal | None
    spread_bps: Decimal | None
    bid_depth_usd: Decimal
    ask_depth_usd: Decimal
    balanced_depth_usd: Decimal
    book_age_ms: Decimal
    fee_rate_bps: Decimal | None
    reasons: tuple[str, ...]
    meets_quality_criteria: bool
    criteria_failures: tuple[str, ...]
    spread_points: Decimal = ZERO
    depth_points: Decimal = ZERO
    freshness_points: Decimal = ZERO

    def as_dict(self) -> dict[str, Any]:
        def value(item: Decimal | None) -> str | None:
            return str(item) if item is not None else None

        return {
            "signal_id": self.signal_id,
            "market_id": self.market_id,
            "title": self.title,
            "underlying": self.underlying,
            "category_slug": self.category_slug,
            "quality_score": str(self.quality_score),
            "quality_tier": self.quality_tier,
            "best_bid": value(self.best_bid),
            "best_ask": value(self.best_ask),
            "spread": value(self.spread),
            "spread_bps": value(self.spread_bps),
            "bid_depth_usd": str(self.bid_depth_usd),
            "ask_depth_usd": str(self.ask_depth_usd),
            "balanced_depth_usd": str(self.balanced_depth_usd),
            "book_age_ms": str(self.book_age_ms),
            "fee_rate_bps": value(self.fee_rate_bps),
            "reasons": list(self.reasons),
            "meets_quality_criteria": self.meets_quality_criteria,
            "criteria_failures": list(self.criteria_failures),
            "score_components": {
                "spread_points": str(self.spread_points.quantize(Decimal("0.01"))),
                "depth_points": str(self.depth_points.quantize(Decimal("0.01"))),
                "freshness_points": str(self.freshness_points.quantize(Decimal("0.01"))),
            },
            "directional_recommendation": None,
        }


def build_market_quality_signal(
    market: CanonicalMarket,
    book: OrderBook,
    *,
    now_ms: int,
    max_staleness_ms: Decimal | int | float = Decimal("2500"),
    depth_levels: int = 3,
    target_depth_usd: Decimal = Decimal("100"),
    target_spread: Decimal = Decimal("0.10"),
    max_spread: Decimal | None = None,
    min_balanced_depth_usd: Decimal | None = None,
) -> MarketQualitySignal:
    """Score visible market quality on a transparent 0–100 scale.

    Score weights: spread 40%, two-sided depth 35%, and freshness 25%.
    Depth is marked against the thinner side of the top ``depth_levels``;
    so a one-sided book cannot score as liquid. These are descriptive filters,
    not venue-independent standards or trading signals.
    """
    if market.market_id != book.market_id or market.market_id <= 0:
        raise ValueError("market and order-book IDs must match and be positive")
    max_age = Decimal(str(max_staleness_ms))
    spread_limit = Decimal(str(max_spread)) if max_spread is not None else target_spread
    depth_floor = (
        Decimal(str(min_balanced_depth_usd))
        if min_balanced_depth_usd is not None
        else target_depth_usd
    )
    if (
        depth_levels <= 0
        or not target_depth_usd.is_finite()
        or target_depth_usd <= ZERO
        or not target_spread.is_finite()
        or target_spread <= ZERO
        or not max_age.is_finite()
        or max_age <= ZERO
    ):
        raise ValueError("quality-score thresholds must be finite and positive")
    if not spread_limit.is_finite() or spread_limit <= ZERO:
        raise ValueError("max_spread must be finite and positive")
    if not depth_floor.is_finite() or depth_floor <= ZERO:
        raise ValueError("min_balanced_depth_usd must be finite and positive")
    if book.timestamp_ms <= 0:
        raise ValueError("book timestamp is required for a freshness score")

    age_ms = Decimal(str(abs(now_ms - book.timestamp_ms)))
    spread = (
        book.best_ask.price - book.best_bid.price
        if book.best_bid is not None and book.best_ask is not None
        else None
    )
    spread_score = ZERO
    if spread is not None and spread >= ZERO:
        spread_score = max(ZERO, ONE - min(ONE, spread / target_spread)) * Decimal("40")

    bid_depth = sum(
        (level.price * level.shares for level in book.bids[:depth_levels]),
        ZERO,
    )
    ask_depth = sum(
        (level.price * level.shares for level in book.asks[:depth_levels]),
        ZERO,
    )
    balanced_depth = min(bid_depth, ask_depth)
    depth_score = (
        min(ONE, balanced_depth / target_depth_usd) * Decimal("35")
    )
    freshness_score = max(
        ZERO,
        ONE - min(ONE, age_ms / max_age),
    ) * Decimal("25")
    score = (spread_score + depth_score + freshness_score).quantize(Decimal("0.01"))

    if score >= Decimal("75"):
        tier = "high_quality"
    elif score >= Decimal("50"):
        tier = "watch"
    else:
        tier = "low_quality"

    reasons: list[str] = []
    if spread is None:
        reasons.append("two_sided_quote_missing")
    elif spread >= ZERO and spread <= target_spread / Decimal("4"):
        reasons.append("tight_spread")
    if balanced_depth >= target_depth_usd:
        reasons.append("two_sided_depth_present")
    elif bid_depth == ZERO or ask_depth == ZERO:
        reasons.append("one_sided_or_empty_depth")
    else:
        reasons.append("thin_two_sided_depth")
    if age_ms <= max_age / Decimal("4"):
        reasons.append("fresh_snapshot")
    else:
        reasons.append("aging_snapshot")

    criteria_failures: list[str] = []
    if spread is None:
        criteria_failures.append("missing_two_sided_quote")
    elif spread < ZERO:
        criteria_failures.append("crossed_book")
    elif spread > spread_limit:
        criteria_failures.append("spread_above_maximum")
    if balanced_depth < depth_floor:
        criteria_failures.append("two_sided_depth_below_minimum")
    if age_ms > max_age:
        criteria_failures.append("book_stale")

    return MarketQualitySignal(
        signal_id=f"quality-{market.market_id}",
        market_id=market.market_id,
        title=market.title,
        underlying=market.underlying,
        category_slug=market.category_slug,
        quality_score=score,
        quality_tier=tier,
        best_bid=book.best_bid.price if book.best_bid else None,
        best_ask=book.best_ask.price if book.best_ask else None,
        spread=spread,
        spread_bps=spread * BPS if spread is not None else None,
        bid_depth_usd=bid_depth,
        ask_depth_usd=ask_depth,
        balanced_depth_usd=balanced_depth,
        book_age_ms=age_ms,
        fee_rate_bps=market.fee_rate_bps,
        reasons=tuple(reasons),
        meets_quality_criteria=not criteria_failures,
        criteria_failures=tuple(criteria_failures),
        spread_points=spread_score,
        depth_points=depth_score,
        freshness_points=freshness_score,
    )
