"""Canonical market model.

Relationships are proven from structured fields only — free-text titles
are stored for display but NEVER used for matching (see AGENTS.md §1).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class CanonicalMarket:
    market_id: int
    title: str = ""  # display only; ignored by the prover
    underlying: str = ""
    resolution_source: str = ""
    tie_break_rule: str = ""
    void_policy: str = ""
    observation_mode: str = ""
    window_start: str = ""
    window_end: str = ""
    threshold: Decimal | None = None
    decimal_precision: int = 3
    category_slug: str = ""
    resolution_polarity: str = ""  # e.g. "above" / "below"; structured field only
    fee_rate_bps: Decimal | None = None  # Predict market taker fee from the API

    def canonical_key(self) -> tuple[Any, ...]:
        """Structured identity used by the relationship prover (no title)."""
        return (
            self.underlying,
            self.resolution_source,
            self.tie_break_rule,
            self.void_policy,
            self.observation_mode,
            self.window_start,
            self.window_end,
            self.threshold,
            self.resolution_polarity,
        )


def _dec_or_none(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _structured_underlying(data: dict[str, Any]) -> str:
    """Extract only explicit canonical asset fields or documented crypto symbols.

    Predict's CRYPTO_UP_DOWN markets publish ``variantData.priceFeedSymbol``;
    titles and free-form descriptions are deliberately never used.
    """
    direct = data.get("underlying", data.get("symbol", ""))
    if isinstance(direct, str) and direct.strip():
        return direct.strip().upper()

    candidates: list[Any] = []
    for key in ("variantData", "variantDetails"):
        nested = data.get(key)
        if isinstance(nested, dict):
            candidates.append(nested)
            crypto = nested.get("crypto")
            if isinstance(crypto, dict):
                candidates.append(crypto)
    for candidate in candidates:
        symbol = candidate.get("priceFeedSymbol", candidate.get("symbol", ""))
        if not isinstance(symbol, str) or not symbol.strip():
            continue
        normalized = symbol.strip().upper().rsplit(":", 1)[-1]
        compact = normalized.replace("/", "").replace("-", "").replace("_", "")
        if normalized == "BNB" or compact in {"BNBUSD", "BNBUSDT"}:
            return "BNB"
    return ""


def from_market_payload(payload: dict[str, Any]) -> CanonicalMarket:
    """Build a CanonicalMarket from a Predict.fun market payload."""
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        data = {}
    mid = data.get("id", data.get("marketId", 0))
    try:
        market_id = int(mid)
    except (TypeError, ValueError):
        market_id = 0
    precision = data.get("decimalPrecision", 3)
    try:
        precision = int(precision)
    except (TypeError, ValueError):
        precision = 3
    underlying = _structured_underlying(data)
    fee_rate_bps = _dec_or_none(data.get("feeRateBps", data.get("fee_rate_bps")))
    if fee_rate_bps is not None and (not fee_rate_bps.is_finite() or fee_rate_bps < Decimal("0")):
        fee_rate_bps = None
    return CanonicalMarket(
        market_id=market_id,
        title=str(data.get("title", "")),
        underlying=underlying,
        resolution_source=str(data.get("resolutionSource", data.get("resolution_source", ""))),
        tie_break_rule=str(data.get("tieBreakRule", data.get("tie_break_rule", ""))),
        void_policy=str(data.get("voidPolicy", data.get("void_policy", ""))),
        observation_mode=str(data.get("observationMode", data.get("observation_mode", ""))),
        window_start=str(data.get("windowStart", data.get("window_start", ""))),
        window_end=str(data.get("windowEnd", data.get("window_end", ""))),
        threshold=_dec_or_none(data.get("threshold", data.get("strike"))),
        decimal_precision=precision,
        category_slug=str(data.get("categorySlug", data.get("category_slug", ""))),
        resolution_polarity=str(data.get("resolutionPolarity", data.get("resolution_polarity", ""))).lower(),
        fee_rate_bps=fee_rate_bps,
    )
