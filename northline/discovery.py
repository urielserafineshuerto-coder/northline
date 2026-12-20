"""Structured market discovery and lifecycle filtering."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from northline.adapters.predict_fun import VenueAdapter
from northline.canonical import CanonicalMarket, from_market_payload

ZERO = Decimal("0")
_OPEN_STATUSES = {"REGISTERED", "OPEN", "ACTIVE", "UNPAUSED", "TRADING", "PRICE_PROPOSED", "PRICE_DISPUTED"}
_CLOSED_STATUSES = {"CLOSED", "RESOLVED", "SETTLED", "CANCELLED", "CANCELED", "INACTIVE", "EXPIRED", "PAUSED", "REMOVED"}


def discover_markets(
    adapter: VenueAdapter | None = None,
    *,
    min_liquidity_usd: Decimal = ZERO,
    limit: int = 100,
    payloads: list[dict[str, Any]] | None = None,
    allowed_assets: tuple[str, ...] = ("*",),
) -> list[CanonicalMarket]:
    """Return active markets with structured asset metadata.

    ``("*",)`` accepts any explicitly identified underlying; an explicit tuple
    restricts discovery to those symbols. Market titles are display-only and
    never inspected. Missing asset identity is rejected, never inferred.
    """
    if payloads is None:
        if adapter is None:
            raise ValueError("an adapter or pre-fetched payloads is required")
        payloads = adapter.list_markets(limit=limit)
    if isinstance(allowed_assets, (str, bytes)):
        raise ValueError("allowed_assets must be a symbol sequence, not a string")
    scope = tuple(str(asset).strip().upper() for asset in allowed_assets)
    if not scope or (
        scope != ("*",)
        and (
            "*" in scope
            or len(set(scope)) != len(scope)
            or any(not asset.isalnum() for asset in scope)
        )
    ):
        raise ValueError("allowed_assets must be ('*',) or a unique explicit symbol list")
    markets: list[CanonicalMarket] = []
    for payload in payloads:
        market = from_market_payload(payload)
        underlying = market.underlying.strip().upper()
        if (
            market.market_id <= 0
            or not underlying
            or not 0 <= market.decimal_precision <= 18
        ):
            continue
        if scope != ("*",) and underlying not in scope:
            continue
        if not _is_open_market(payload):
            continue
        liquidity = _explicit_liquidity_usd(payload)
        if liquidity is not None and liquidity < min_liquidity_usd:
            continue
        markets.append(market)
    return markets


def _is_open_market(payload: dict[str, Any]) -> bool:
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        return False
    for key in ("isActive", "active", "isOpen", "open"):
        value = data.get(key)
        if value is False or (isinstance(value, str) and value.strip().lower() in {"false", "0", "no"}):
            return False
    if data.get("isResolved") is True or data.get("resolved") is True:
        return False
    raw_status = data.get("status", "")
    if isinstance(raw_status, dict):
        raw_status = next((raw_status[k] for k in ("value", "name", "status", "code") if isinstance(raw_status.get(k), str)), "")
    status = str(raw_status).strip().upper()
    if status in _CLOSED_STATUSES:
        return False
    raw_trading_status = data.get("tradingStatus", data.get("trading_status", ""))
    if isinstance(raw_trading_status, dict):
        raw_trading_status = next((raw_trading_status[k] for k in ("value", "name", "status", "code") if isinstance(raw_trading_status.get(k), str)), "")
    trading_status = str(raw_trading_status).strip().upper()
    if trading_status and trading_status not in {"OPEN", "TRADING"}:
        return False
    return not status or status in _OPEN_STATUSES


def _explicit_liquidity_usd(payload: dict[str, Any]) -> Decimal | None:
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        return None
    for key in ("liquidityUsd", "liquidity_usd", "liquidity"):
        if key not in data or data[key] is None:
            continue
        try:
            value = Decimal(str(data[key]))
            return value if value.is_finite() else None
        except Exception:
            return None
    return None
