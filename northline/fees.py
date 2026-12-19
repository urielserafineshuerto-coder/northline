"""Exact Predict.fun fee engine.

Maker fee = 0.
Taker fee = (effective_bps / 10000) * min(price, 1 - price) * shares.
BUY fees are deducted in shares (rounded conservatively UP);
SELL fees reduce collateral (rounded conservatively UP).
Referral discounts apply ONLY when verified.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal

ONE = Decimal("1")
ZERO = Decimal("0")
BPS_DENOM = Decimal("10000")


def effective_fee_bps(
    fee_bps: Decimal,
    referral_discount_verified: bool,
    referral_discount_fraction: Decimal,
) -> Decimal:
    if not fee_bps.is_finite() or fee_bps < ZERO:
        raise ValueError("fee_bps must be finite and non-negative")
    if not referral_discount_fraction.is_finite() or not ZERO <= referral_discount_fraction <= ONE:
        raise ValueError("referral discount fraction must be in [0, 1]")
    if referral_discount_verified:
        return fee_bps * (ONE - referral_discount_fraction)
    return fee_bps


def taker_fee_collateral(
    price: Decimal,
    shares: Decimal,
    fee_bps: Decimal,
    referral_discount_verified: bool = False,
    referral_discount_fraction: Decimal = Decimal("0"),
) -> Decimal:
    """Raw taker fee in collateral terms (before rounding)."""
    if not price.is_finite() or not ZERO <= price <= ONE:
        raise ValueError("price must be finite and within [0, 1]")
    if not shares.is_finite() or shares < ZERO:
        raise ValueError("shares must be finite and non-negative")
    eff = effective_fee_bps(fee_bps, referral_discount_verified, referral_discount_fraction)
    return (eff / BPS_DENOM) * min(price, ONE - price) * shares


def _ceil(value: Decimal, precision: int) -> Decimal:
    quantum = Decimal(10) ** -precision
    return value.quantize(quantum, rounding=ROUND_CEILING)


def buy_fee_shares(
    price: Decimal,
    shares: Decimal,
    fee_bps: Decimal,
    referral_discount_verified: bool = False,
    referral_discount_fraction: Decimal = Decimal("0"),
    precision: int = 6,
) -> Decimal:
    """BUY fee deducted in shares, rounded UP (conservative ceiling)."""
    if not 0 <= precision <= 18:
        raise ValueError("fee precision must be between 0 and 18")
    raw = taker_fee_collateral(
        price, shares, fee_bps, referral_discount_verified, referral_discount_fraction
    )
    if raw <= ZERO:
        return ZERO
    # Fee in shares = fee_collateral / price, ceiling-rounded.
    return _ceil(raw / price, precision)


def sell_fee_collateral(
    price: Decimal,
    shares: Decimal,
    fee_bps: Decimal,
    referral_discount_verified: bool = False,
    referral_discount_fraction: Decimal = Decimal("0"),
    precision: int = 6,
) -> Decimal:
    """SELL fee deducted from collateral proceeds, rounded UP."""
    if not 0 <= precision <= 18:
        raise ValueError("fee precision must be between 0 and 18")
    raw = taker_fee_collateral(
        price, shares, fee_bps, referral_discount_verified, referral_discount_fraction
    )
    if raw <= ZERO:
        return ZERO
    return _ceil(raw, precision)


def maker_fee(*args: object, **kwargs: object) -> Decimal:
    """Maker fee is always zero on Predict.fun."""
    return ZERO
