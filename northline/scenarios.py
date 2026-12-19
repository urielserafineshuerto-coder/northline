"""Worst-case scenario proof engine.

Verified arbitrage strictly requires guaranteed_profit > 0 across every
valid settlement scenario after all fees, with deterministic
settlement_confidence == 1.0. Share-deducted BUY fees are never
double-counted: payout uses net_shares directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from itertools import product
from typing import Any

ZERO = Decimal("0")
ONE = Decimal("1")


@dataclass(frozen=True)
class Leg:
    """One executed leg: net shares held and cash paid (positive = cost)."""

    market_id: int
    outcome: str  # "YES" or "NO"
    net_shares: Decimal
    cost: Decimal  # gross collateral paid (BUY) or received (SELL, negative cost)


@dataclass(frozen=True)
class ScenarioResult:
    guaranteed_profit: Decimal
    profits_by_scenario: dict[str, Decimal]
    verified: bool
    settlement_confidence: Decimal


def _payout(leg: Leg, resolves_yes: bool) -> Decimal:
    """Signed payout for a leg; negative shares represent a short position."""
    if leg.outcome == "YES":
        return leg.net_shares if resolves_yes else ZERO
    if leg.outcome == "NO":
        return ZERO if resolves_yes else leg.net_shares
    raise ValueError(f"Unknown outcome: {leg.outcome!r}")


def evaluate_legs(
    legs: list[Leg],
    settlement_confidence: Decimal = ONE,
    settlement_groups: dict[int, str] | None = None,
) -> ScenarioResult:
    """Evaluate exact payout across every supported settlement scenario.

    Markets are independent unless explicitly mapped into a common
    ``settlement_groups`` identity by a successful structured-field proof.
    Signed ``net_shares`` correctly model both long and short positions.
    """
    groups = settlement_groups or {}
    market_group = {leg.market_id: groups.get(leg.market_id, f"market:{leg.market_id}") for leg in legs}
    group_names = sorted(set(market_group.values()))
    profits: dict[str, Decimal] = {}
    for combo in product((False, True), repeat=len(group_names)):
        resolution = dict(zip(group_names, combo))
        label = ",".join(f"{group}:{'YES' if resolution[group] else 'NO'}" for group in group_names)
        total_payout = sum(
            (_payout(leg, resolution[market_group[leg.market_id]]) for leg in legs), ZERO
        )
        total_cost = sum((leg.cost for leg in legs), ZERO)
        profits[label] = total_payout - total_cost
    guaranteed = min(profits.values()) if profits else ZERO
    verified = guaranteed > ZERO and settlement_confidence == ONE
    return ScenarioResult(
        guaranteed_profit=guaranteed,
        profits_by_scenario=profits,
        verified=verified,
        settlement_confidence=settlement_confidence,
    )


def evaluate_bundle(
    legs: list[Leg],
    *,
    slippage_buffer: Decimal = ZERO,
    safety_buffer: Decimal = ZERO,
    settlement_confidence: Decimal = ONE,
    settlement_groups: dict[int, str] | None = None,
) -> ScenarioResult:
    """Evaluate a bundle net of buffers; groups require an external proof."""
    result = evaluate_legs(legs, settlement_confidence, settlement_groups)
    adjusted = result.guaranteed_profit - slippage_buffer - safety_buffer
    adjusted_profits = {
        k: v - slippage_buffer - safety_buffer
        for k, v in result.profits_by_scenario.items()
    }
    verified = adjusted > ZERO and settlement_confidence == ONE
    return ScenarioResult(
        guaranteed_profit=adjusted,
        profits_by_scenario=adjusted_profits,
        verified=verified,
        settlement_confidence=settlement_confidence,
    )
