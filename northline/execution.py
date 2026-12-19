"""Depth-aware execution calculator.

Walks resting depth for each leg, applies exact fees, and proves the
bundle with the worst-case scenario engine. Never assumes liquidity
beyond resting levels; never merges partial WS deltas.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from northline.orderbook import OrderBook, derive_no_book, walk_order_book
from northline.scenarios import Leg, evaluate_bundle

ZERO = Decimal("0")


@dataclass(frozen=True)
class ExecutionResult:
    legs: tuple[Leg, ...]
    gross_cost: Decimal
    guaranteed_profit: Decimal
    net_edge_bps: Decimal
    verified: bool
    fully_filled: bool


def execute_bundle(
    book: OrderBook,
    *,
    outcome: str,
    side: str,
    quantity: Decimal,
    fee_bps: Decimal = Decimal("100"),
    slippage_buffer: Decimal = ZERO,
    safety_buffer: Decimal = ZERO,
    settlement_confidence: Decimal = Decimal("1.0"),
) -> ExecutionResult:
    """Execute one leg against the YES book (or derived NO book)."""
    outcome = outcome.upper()
    side = side.upper()
    if outcome not in ("YES", "NO"):
        raise ValueError("outcome must be YES or NO")
    if side not in ("BUY", "SELL"):
        raise ValueError("side must be BUY or SELL")
    use_book = book if outcome == "YES" else derive_no_book(book)
    walk = walk_order_book(
        use_book, side, quantity, fee_bps=fee_bps
    )
    normalized_side = side.upper()
    if normalized_side == "BUY":
        cost = walk.gross_collateral
        position_shares = walk.net_shares
    else:
        cost = -(walk.gross_collateral - walk.total_fee_collateral)
        position_shares = -walk.filled_quantity
    leg = Leg(
        market_id=book.market_id,
        outcome=outcome,
        net_shares=position_shares,
        cost=cost,
    )
    scenario = evaluate_bundle(
        [leg],
        slippage_buffer=slippage_buffer,
        safety_buffer=safety_buffer,
        settlement_confidence=settlement_confidence,
    )
    # Net edge vs $1 payout on the filled quantity.
    payout = walk.net_shares
    edge = (payout - cost) / payout * Decimal("10000") if payout > ZERO else ZERO
    return ExecutionResult(
        legs=(leg,),
        gross_cost=cost,
        guaranteed_profit=scenario.guaranteed_profit,
        net_edge_bps=edge,
        verified=scenario.verified and walk.fully_filled,
        fully_filled=walk.fully_filled,
    )


def execute_yes_no_bundle(
    book: OrderBook,
    *,
    quantity: Decimal,
    fee_bps: Decimal = Decimal("100"),
    slippage_buffer: Decimal = ZERO,
    safety_buffer: Decimal = ZERO,
    settlement_confidence: Decimal = Decimal("1.0"),
) -> ExecutionResult:
    """Buy YES + NO on the same market (the core complement arbitrage).

    Long bundle: buy YES at ask and NO at ask; one side always pays $1.
    """
    yes_walk = walk_order_book(book, "BUY", quantity, fee_bps=fee_bps)
    no_book = derive_no_book(book)
    no_walk = walk_order_book(no_book, "BUY", quantity, fee_bps=fee_bps)
    legs = (
        Leg(book.market_id, "YES", yes_walk.net_shares, yes_walk.gross_collateral),
        Leg(book.market_id, "NO", no_walk.net_shares, no_walk.gross_collateral),
    )
    scenario = evaluate_bundle(
        list(legs),
        slippage_buffer=slippage_buffer,
        safety_buffer=safety_buffer,
        settlement_confidence=settlement_confidence,
    )
    gross = yes_walk.gross_collateral + no_walk.gross_collateral
    payout = min(yes_walk.net_shares, no_walk.net_shares)
    edge = (payout - gross) / payout * Decimal("10000") if payout > ZERO else ZERO
    fully = yes_walk.fully_filled and no_walk.fully_filled
    return ExecutionResult(
        legs=legs,
        gross_cost=gross,
        guaranteed_profit=scenario.guaranteed_profit,
        net_edge_bps=edge,
        verified=scenario.verified and fully,
        fully_filled=fully,
    )
