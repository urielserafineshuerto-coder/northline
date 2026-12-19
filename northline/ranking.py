"""Ranking, classification & lifecycle for arbitrage opportunities."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")


@dataclass(frozen=True)
class Opportunity:
    """A candidate arbitrage bundle with worst-case proof."""

    opportunity_id: str
    strategy: str  # "A".."E"
    market_ids: tuple[int, ...]
    legs: tuple[dict[str, Any], ...]  # {"market_id", "outcome", "side", "price", "shares"}
    gross_cost: Decimal
    guaranteed_profit: Decimal
    net_edge_bps: Decimal
    settlement_confidence: Decimal
    verified: bool
    status: str  # "candidate" | "verified" | "rejected"
    size_shares: Decimal = ZERO

    def as_dict(self) -> dict[str, Any]:
        return {
            "opportunity_id": self.opportunity_id,
            "strategy": self.strategy,
            "market_ids": list(self.market_ids),
            "legs": list(self.legs),
            "gross_cost": str(self.gross_cost),
            "guaranteed_profit": str(self.guaranteed_profit),
            "net_edge_bps": str(self.net_edge_bps),
            "settlement_confidence": str(self.settlement_confidence),
            "verified": self.verified,
            "status": self.status,
            "size_shares": str(self.size_shares),
        }


def classify(guaranteed_profit: Decimal, confidence: Decimal) -> str:
    if guaranteed_profit > ZERO and confidence == Decimal("1.0"):
        return "verified"
    return "rejected"


def rank(opportunities: list[Opportunity]) -> list[Opportunity]:
    """Sort verified-first, then by guaranteed profit descending."""
    return sorted(
        opportunities,
        key=lambda o: (0 if o.verified else 1, -o.guaranteed_profit),
    )
