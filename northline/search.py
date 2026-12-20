"""Automated read-only market discovery and market-quality scan."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import time
from typing import Any

from northline.adapters.predict_fun import (
    MAX_MARKET_PAGE_SIZE,
    MAX_MARKETS_PER_DISCOVERY,
    VenueAdapter,
)
from northline.canonical import CanonicalMarket, from_market_payload
from northline.discovery import discover_markets
from northline.engine import Engine
from northline.orderbook import OrderBook, parse_orderbook
from northline.market_quality import MarketQualitySignal

MAX_PARALLEL_ORDERBOOK_BATCHES = 4


@dataclass(frozen=True)
class SearchResult:
    markets: tuple[CanonicalMarket, ...]
    books: dict[int, OrderBook]
    signals: tuple[MarketQualitySignal, ...]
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
        selected_count = len(self.markets)
        scored_count = len(self.signals)
        criteria_met_count = sum(signal.meets_quality_criteria for signal in self.signals)
        criteria_failed_count = scored_count - criteria_met_count
        coverage_ratio = (
            scored_count / self.eligible_count if self.eligible_count else 1.0
        )
        cycle_complete = (
            selected_count >= self.eligible_count
            and scored_count >= selected_count
        )
        return {
            "markets_listed": self.listed_count,
            "eligible_markets": self.eligible_count,
            "markets_selected": selected_count,
            "markets_scanned": self.scanned_count,
            "markets_scored": scored_count,
            "markets_meeting_quality_criteria": criteria_met_count,
            "markets_below_quality_criteria": criteria_failed_count,
            "coverage_ratio": round(min(1.0, coverage_ratio), 4),
            "coverage_complete": not self.universe_truncated and cycle_complete,
            "scan_offset": self.scan_offset,
            "next_scan_offset": self.next_scan_offset,
            "universe_truncated": self.universe_truncated,
            "structured_underlying_counts": dict(self.structured_underlying_counts or {}),
            "discovery_elapsed_ms": round(self.discovery_elapsed_ms, 2),
            "orderbooks_elapsed_ms": round(self.orderbooks_elapsed_ms, 2),
        }


def scan_market_quality(
    adapter: VenueAdapter,
    *,
    engine: Engine | None = None,
    market_limit: int = 10_000,
    page_size: int = 100,
    markets_per_cycle: int | None = None,
    scan_offset: int = 0,
    allowed_assets: tuple[str, ...] = ("*",),
) -> SearchResult:
    """Paginate the market directory and scan a rotating book slice.

    The adapter keeps a short per-session universe cache; orderbooks are
    refreshed every cycle. By default, the entire discovered universe up to
    ``market_limit`` is scanned; pass ``markets_per_cycle`` for a rotating slice.
    Only explicitly structured asset metadata is accepted.
    """
    if (
        isinstance(market_limit, bool)
        or not isinstance(market_limit, int)
        or not 1 <= market_limit <= MAX_MARKETS_PER_DISCOVERY
    ):
        raise ValueError(
            f"market_limit must be between 1 and {MAX_MARKETS_PER_DISCOVERY}"
        )
    if (
        isinstance(page_size, bool)
        or not isinstance(page_size, int)
        or not 1 <= page_size <= MAX_MARKET_PAGE_SIZE
    ):
        raise ValueError(f"page_size must be between 1 and {MAX_MARKET_PAGE_SIZE}")
    if markets_per_cycle is not None and (
        isinstance(markets_per_cycle, bool)
        or not isinstance(markets_per_cycle, int)
        or not 1 <= markets_per_cycle <= min(MAX_MARKETS_PER_DISCOVERY, market_limit)
    ):
        raise ValueError(
            f"markets_per_cycle must be between 1 and market_limit ({market_limit})"
        )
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
    cycle_limit = market_limit if markets_per_cycle is None else markets_per_cycle
    count = min(cycle_limit, len(eligible))
    selected = [eligible[(start + idx) % len(eligible)] for idx in range(count)]

    books: dict[int, OrderBook] = {}
    alerts: list[Any] = []
    books_started = time.perf_counter()
    get_orderbooks = getattr(adapter, "get_orderbooks", None)
    if callable(get_orderbooks):
        payloads_by_id: dict[int, dict[str, Any]] = {}
        market_ids = [market.market_id for market in selected]
        chunks = [market_ids[i:i + 100] for i in range(0, len(market_ids), 100)]

        def fetch_batch(chunk: list[int]) -> tuple[list[int], dict[int, dict[str, Any]], Exception | None]:
            try:
                return chunk, get_orderbooks(chunk), None
            except Exception as exc:
                return chunk, {}, exc

        supports_concurrent_batches = (
            getattr(adapter, "supports_concurrent_orderbook_batches", False) is True
        )
        if len(chunks) <= 1 or not supports_concurrent_batches:
            batch_results = map(fetch_batch, chunks)
            for chunk, batch, error in batch_results:
                if error is not None:
                    alerts.append({
                        "kind": "batch_market_data_error",
                        "market_ids": chunk,
                        "detail": str(error),
                    })
                else:
                    payloads_by_id.update(batch)
        else:
            with ThreadPoolExecutor(
                max_workers=min(MAX_PARALLEL_ORDERBOOK_BATCHES, len(chunks)),
                thread_name_prefix="northline-orderbooks",
            ) as executor:
                for chunk, batch, error in executor.map(fetch_batch, chunks):
                    if error is not None:
                        alerts.append({
                            "kind": "batch_market_data_error",
                            "market_ids": chunk,
                            "detail": str(error),
                        })
                    else:
                        payloads_by_id.update(batch)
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
        signals=tuple(result.signals),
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
