"""Optimal position sizing under depth and risk caps."""

from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0")


def optimal_size(
    *,
    depth_shares: Decimal,
    bankroll: Decimal,
    price_sum: Decimal,
    max_per_opportunity: Decimal,
    kelly_fraction: Decimal = Decimal("0.25"),
) -> Decimal:
    """Size shares as min(depth, bankroll*fraction/price_sum, cap/price_sum).

    Fractional Kelly (default 1/4) guards against model error; depth is
    the hard ceiling (never assume liquidity beyond resting levels).
    """
    if price_sum <= ZERO or depth_shares <= ZERO:
        return ZERO
    by_bankroll = bankroll * kelly_fraction / price_sum
    by_cap = max_per_opportunity / price_sum
    return min(depth_shares, by_bankroll, by_cap)
