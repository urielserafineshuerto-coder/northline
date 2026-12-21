"""Canonical market metadata for the read-only quality scanner."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any


@dataclass(frozen=True)
class CanonicalMarket:
    market_id: int
    title: str = ""
    underlying: str = ""
    decimal_precision: int = 3
    category_slug: str = ""
    fee_rate_bps: Decimal | None = None


_COMMON_ASSET_SYMBOLS = {
    "ADA", "AVAX", "BCH", "BNB", "BTC", "BUSD", "DOGE", "DOT", "ETH", "FDUSD",
    "LINK", "LTC", "NEAR", "SHIB", "SOL", "TON", "TRX", "USDC", "USDT", "XRP",
}


def _exact_integer_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    try:
        return int(number)
    except (OverflowError, ValueError):
        return None


def _decimal_or_none(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _normalize_asset_symbol(value: Any) -> str:
    """Normalize only explicit structured asset/feed symbols; never title text."""
    if not isinstance(value, str) or not value.strip():
        return ""
    symbol = value.strip().upper()
    if ":" in symbol:
        head, tail = symbol.rsplit(":", 1)
        # "BTC/USDT:USDT" keeps its base/quote pair; "VENUE:BTCUSDT" drops the prefix.
        symbol = head if "/" in head else tail
    for separator in ("/", "-", "_"):
        if separator in symbol:
            return "".join(char for char in symbol.split(separator, 1)[0] if char.isalnum())
    compact = "".join(char for char in symbol if char.isalnum())
    if compact in _COMMON_ASSET_SYMBOLS:
        return compact
    if compact.endswith("BUSD") and compact[:-4] in _COMMON_ASSET_SYMBOLS:
        return compact[:-4]
    for quote in ("USDT", "USDC", "FDUSD", "TUSD", "USD"):
        if compact.endswith(quote) and len(compact) > len(quote):
            return compact[:-len(quote)]
    return compact


def _structured_underlying(data: dict[str, Any]) -> str:
    for key in (
        "underlying", "underlyingAsset", "underlying_asset", "asset",
        "assetSymbol", "asset_symbol", "symbol",
    ):
        value = data.get(key)
        if isinstance(value, dict):
            value = next(
                (value.get(field) for field in ("symbol", "ticker", "code")
                 if isinstance(value.get(field), str) and value.get(field).strip()),
                "",
            )
        normalized = _normalize_asset_symbol(value)
        if normalized:
            return normalized

    variants = []
    for key in ("variantData", "variantDetails", "variant_data", "variant_details"):
        nested = data.get(key)
        if isinstance(nested, dict):
            variants.append(nested)
            crypto = nested.get("crypto")
            if isinstance(crypto, dict):
                variants.append(crypto)
    for variant in variants:
        for key in (
            "priceFeedSymbol", "price_feed_symbol", "baseAsset", "base_asset",
            "underlying", "asset", "assetSymbol", "asset_symbol", "symbol", "ticker",
        ):
            value = variant.get(key)
            normalized = _normalize_asset_symbol(value)
            if normalized:
                return normalized
    return ""


def from_market_payload(payload: dict[str, Any]) -> CanonicalMarket:
    """Parse display and structured identity metadata from an API market row."""
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        data = {}
    market_id = _exact_integer_or_none(data.get("id", data.get("marketId", 0))) or 0
    raw_precision = data.get("decimalPrecision", 3)
    precision = 3 if raw_precision is None else _exact_integer_or_none(raw_precision)
    if precision is None:
        precision = -1
    fee = _decimal_or_none(data.get("feeRateBps", data.get("fee_rate_bps")))
    if fee is not None and fee < Decimal("0"):
        fee = None
    category = data.get("categorySlug", data.get("category_slug", ""))
    title = data.get("title", "")
    return CanonicalMarket(
        market_id=market_id,
        title=title if isinstance(title, str) else str(title),
        underlying=_structured_underlying(data),
        decimal_precision=precision,
        category_slug=category if isinstance(category, str) else str(category),
        fee_rate_bps=fee,
    )
