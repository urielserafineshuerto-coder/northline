"""Automated read-only market search and opportunity scan."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import time
from typing import Any

from northline.adapters.predict_fun import VenueAdapter
from northline.canonical import CanonicalMarket, from_market_payload
from northline.discovery import discover_markets
from northline.engine import Engine
from northline.orderbook import OrderBook, parse_orderbook
from northline.ranking import Opportunity


@dataclass(frozen=True)
class SearchResult:
    markets: tuple[CanonicalMarket, ...]
    books: dict[int, OrderBook]
    opportunities: tuple[Opportunity, ...]
    alerts: tuple[Any, ...]
    listed_count: int
    eligible_count: int
    scanned_count: int
    scan_offset: int
    next_scan_offset: int
    universe_truncated: bool = False
    discovery_elapsed_ms: float = 0.0
    orderbooks_elapsed_ms: float = 0.0
    structured_underlying_counts: dict[str, int] | None = None

    def diagnostics(self) -> dict[str, Any]:
        return {
            "markets_listed": self.listed_count,
            "eligible_markets": self.eligible_count,
            "markets_scanned": self.scanned_count,
            "scan_offset": self.scan_offset,
            "next_scan_offset": self.next_scan_offset,
            "universe_truncated": self.universe_truncated,
            "structured_underlying_counts": dict(self.structured_underlying_counts or {}),
            "discovery_elapsed_ms": round(self.discovery_elapsed_ms, 2),
            "orderbooks_elapsed_ms": round(self.orderbooks_elapsed_ms, 2),
        }


def search_opportunities(
    adapter: VenueAdapter,
    *,
    engine: Engine | None = None,
    market_limit: int = 1000,
    page_size: int = 100,
    markets_per_cycle: int = 100,
    scan_offset: int = 0,
    allowed_assets: tuple[str, ...] = ("*",),
) -> SearchResult:
    """Paginate the market directory and scan a rotating book slice.

    The adapter keeps a short per-session universe cache; orderbooks are
    refreshed every cycle. Only explicitly structured asset metadata is accepted.
    """
    if market_limit <= 0 or page_size <= 0 or markets_per_cycle <= 0:
        raise ValueError("market limits must be positive")
    discovery_started = time.perf_counter()
    list_all = getattr(adapter, "list_all_markets", None)
    if callable(list_all):
        listed = list_all(max_markets=market_limit, page_size=page_size)
        truncated = bool(getattr(adapter, "market_cache_truncated", False))
    else:
        listed = adapter.list_markets(limit=market_limit)
        truncated = False
    structured_counts = Counter(
        market.underlying or "unclassified"
        for market in (from_market_payload(payload) for payload in listed)
    )
    eligible = discover_markets(
        adapter,
        min_liquidity_usd=Decimal("0"),
        limit=market_limit,
        payloads=listed,
        allowed_assets=allowed_assets,
    )
    discovery_elapsed_ms = (time.perf_counter() - discovery_started) * 1000
    if not eligible:
        return SearchResult(
            (), {}, (), (), len(listed), 0, 0, 0, 0, truncated,
            discovery_elapsed_ms=discovery_elapsed_ms,
            structured_underlying_counts=dict(sorted(structured_counts.items())),
        )

    start = scan_offset % len(eligible)
    count = min(markets_per_cycle, len(eligible))
    selected = [eligible[(start + idx) % len(eligible)] for idx in range(count)]
    books: dict[int, OrderBook] = {}
    alerts: list[Any] = []
    books_started = time.perf_counter()
    get_orderbooks = getattr(adapter, "get_orderbooks", None)
    if callable(get_orderbooks):
        payloads_by_id: dict[int, dict[str, Any]] = {}
        market_ids = [market.market_id for market in selected]
        for start_index in range(0, len(market_ids), 100):
            chunk = market_ids[start_index:start_index + 100]
            try:
                payloads_by_id.update(get_orderbooks(chunk))
            except Exception as exc:
                alerts.append({
                    "kind": "batch_market_data_error",
                    "market_ids": chunk,
                    "detail": str(exc),
                })
        for market in selected:
            payload = payloads_by_id.get(market.market_id)
            if payload is None:
                alerts.append({
                    "market_id": market.market_id,
                    "kind": "market_data_missing",
                    "detail": "No orderbook returned for requested market",
                })
                continue
            try:
                books[market.market_id] = parse_orderbook(
                    payload,
                    market.market_id,
                    market.decimal_precision,
                    strict_crossed_check=False,
                )
            except Exception as exc:
                alerts.append({"market_id": market.market_id, "kind": "market_data_error", "detail": str(exc)})
    else:
        for market in selected:
            try:
                payload = adapter.get_orderbook(market.market_id)
                books[market.market_id] = parse_orderbook(
                    payload,
                    market.market_id,
                    market.decimal_precision,
                    strict_crossed_check=False,
                )
            except Exception as exc:
                alerts.append({
                    "market_id": market.market_id,
                    "kind": "market_data_error",
                    "detail": str(exc),
                })

    result = (engine or Engine()).scan_once(
        books,
        {market.market_id: market for market in selected},
    )
    orderbooks_elapsed_ms = (time.perf_counter() - books_started) * 1000
    next_offset = (start + count) % len(eligible)
    return SearchResult(
        markets=tuple(selected),
        books=books,
        opportunities=tuple(result.opportunities),
        alerts=tuple(result.alerts) + tuple(alerts),
        listed_count=len(listed),
        eligible_count=len(eligible),
        scanned_count=len(books),
        scan_offset=start,
        next_scan_offset=next_offset,
        universe_truncated=truncated,
        discovery_elapsed_ms=discovery_elapsed_ms,
        orderbooks_elapsed_ms=orderbooks_elapsed_ms,
        structured_underlying_counts=dict(sorted(structured_counts.items())),
    )
