"""Shared helpers for strategies A–E."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from northline.orderbook import OrderBook, derive_no_book, walk_order_book
from northline.ranking import Opportunity
from northline.scenarios import Leg, evaluate_bundle

ZERO = Decimal("0")
ONE = Decimal("1")


def fee_for_market(
    market_id: int,
    market_fee_bps: dict[int, Decimal] | None,
    default_fee_bps: Decimal,
) -> Decimal:
    """Use the venue's explicit market fee, falling back only for replay calls."""
    if market_fee_bps is not None and market_id in market_fee_bps:
        return Decimal(str(market_fee_bps[market_id]))
    return Decimal(str(default_fee_bps))


def _edge_bps(payout: Decimal, cost: Decimal) -> Decimal:
    if payout <= ZERO:
        return ZERO
    return (payout - cost) / payout * Decimal("10000")


def make_opportunity(
    *,
    strategy: str,
    market_ids: tuple[int, ...],
    legs: list[Leg],
    gross_cost: Decimal,
    payout: Decimal,
    size_shares: Decimal,
    slippage_buffer: Decimal = ZERO,
    safety_buffer: Decimal = ZERO,
    settlement_confidence: Decimal = ONE,
    settlement_groups: dict[int, str] | None = None,
) -> Opportunity:
    scenario = evaluate_bundle(
        legs,
        slippage_buffer=slippage_buffer,
        safety_buffer=safety_buffer,
        settlement_confidence=settlement_confidence,
        settlement_groups=settlement_groups,
    )
    verified = scenario.verified
    risk_cost = sum((max(leg.cost, ZERO) for leg in legs), ZERO)
    edge_bps = (scenario.guaranteed_profit / risk_cost * Decimal("10000")) if risk_cost > ZERO else ZERO
    return Opportunity(
        opportunity_id=f"{strategy}-{'-'.join(str(m) for m in market_ids)}",
        strategy=strategy,
        market_ids=market_ids,
        legs=tuple(
            {
                "market_id": leg.market_id,
                "outcome": leg.outcome,
                "net_shares": str(leg.net_shares),
                "side": "BUY" if leg.net_shares >= ZERO else "SELL",
                "cost": str(leg.cost),
            }
            for leg in legs
        ),
        gross_cost=gross_cost,
        guaranteed_profit=scenario.guaranteed_profit,
        net_edge_bps=edge_bps,
        settlement_confidence=settlement_confidence,
        verified=verified,
        status="verified" if verified else "rejected",
        size_shares=size_shares,
    )


def depth_for(book: OrderBook, outcome: str) -> Decimal:
    """Total resting shares on the ask side for YES or NO."""
    use = book if outcome == "YES" else derive_no_book(book)
    return sum((lv.shares for lv in use.asks), ZERO)
