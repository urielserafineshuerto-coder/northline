"""Execution risk & paper simulator (deterministic, seeded)."""

from __future__ import annotations

import random
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from northline.execution import execute_yes_no_bundle
from northline.orderbook import OrderBook
from northline.ranking import Opportunity

ZERO = Decimal("0")


@dataclass(frozen=True)
class PaperFill:
    market_id: int
    quantity: Decimal
    gross_cost: Decimal
    guaranteed_profit: Decimal
    verified: bool
    pnl: Decimal


def simulate_opportunity(
    opportunity: Opportunity,
    *,
    seed: int = 42,
    partial_fill_probability: Decimal = Decimal("0.05"),
    leg_failure_probability: Decimal = Decimal("0.01"),
) -> PaperFill:
    """Simulate only a previously verified candidate; honor seeded faults."""
    rng = random.Random(seed)
    market_id = opportunity.market_ids[0] if opportunity.market_ids else 0
    if not opportunity.verified or rng.random() < float(leg_failure_probability):
        return PaperFill(market_id, ZERO, ZERO, ZERO, False, ZERO)
    fraction = Decimal("0.5") if rng.random() < float(partial_fill_probability) else Decimal("1")
    quantity = opportunity.size_shares * fraction
    cash_outlay = sum(
        (max(Decimal(str(leg.get("cost", "0"))), ZERO) for leg in opportunity.legs), ZERO
    ) * fraction
    pnl = opportunity.guaranteed_profit * fraction
    return PaperFill(
        market_id=market_id,
        quantity=quantity,
        gross_cost=cash_outlay,
        guaranteed_profit=pnl,
        verified=pnl > ZERO,
        pnl=pnl,
    )


def simulate_yes_no(
    book: OrderBook,
    *,
    quantity: Decimal,
    fee_bps: Decimal = Decimal("100"),
    seed: int = 42,
    partial_fill_probability: Decimal = Decimal("0.05"),
    leg_failure_probability: Decimal = Decimal("0.01"),
) -> PaperFill:
    """Paper-simulate a YES+NO bundle with seeded fault injection.

    Deterministic for a given seed so replays and tests are reproducible.
    """
    rng = random.Random(seed)
    # Fault injection: leg failure -> no fill; partial -> half fill.
    if rng.random() < float(leg_failure_probability):
        return PaperFill(book.market_id, ZERO, ZERO, ZERO, False, ZERO)
    qty = quantity
    if rng.random() < float(partial_fill_probability):
        qty = quantity / Decimal("2")
    result = execute_yes_no_bundle(book, quantity=qty, fee_bps=fee_bps)
    pnl = result.guaranteed_profit if result.verified else ZERO
    return PaperFill(
        market_id=book.market_id,
        quantity=qty,
        gross_cost=result.gross_cost,
        guaranteed_profit=result.guaranteed_profit,
        verified=result.verified,
        pnl=pnl,
    )
