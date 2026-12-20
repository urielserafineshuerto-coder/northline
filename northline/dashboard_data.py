"""Snapshot builder for the read-only market-quality hunter."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
import os
import random
import time
from typing import Any

from northline.canonical import CanonicalMarket
from northline.config import load_settings
from northline.engine import Engine
from northline.orderbook import OrderBook, PriceLevel
from northline.search import scan_market_quality

ZERO = Decimal("0")


def _synthetic_books(seed: int = 42) -> tuple[dict[int, OrderBook], dict[int, CanonicalMarket]]:
    """Build deterministic sample markets with varied book quality."""
    rng = random.Random(seed)
    specifications = [
        (1, "BNB", "0.390", "0.400", "500"),
        (2, "ETH", "0.580", "0.610", "220"),
        (3, "BTC", "0.470", "0.490", "900"),
        (4, "SOL", "0.300", "0.370", "40"),
    ]
    books: dict[int, OrderBook] = {}
    markets: dict[int, CanonicalMarket] = {}
    now_ms = int(time.time() * 1000)
    for market_id, asset, bid_text, ask_text, depth_text in specifications:
        bid = Decimal(bid_text)
        ask = Decimal(ask_text)
        depth = Decimal(depth_text)
        jitter = Decimal(str(rng.randint(-2, 2))) / Decimal("1000")
        books[market_id] = OrderBook(
            market_id=market_id,
            bids=(PriceLevel(bid + jitter, depth), PriceLevel(bid - Decimal("0.01"), depth / 2)),
            asks=(PriceLevel(ask + jitter, depth), PriceLevel(ask + Decimal("0.01"), depth / 2)),
            timestamp_ms=now_ms,
            decimal_precision=3,
        )
        markets[market_id] = CanonicalMarket(
            market_id=market_id,
            title=f"{asset} sample market {market_id}",
            underlying=asset,
            category_slug="crypto",
            fee_rate_bps=Decimal("100"),
        )
    return books, markets


def _book_to_dict(book: OrderBook) -> dict[str, Any]:
    return {
        "market_id": book.market_id,
        "timestamp_ms": book.timestamp_ms,
        "received_at_ms": book.received_at_ms,
        "yes_bids": [[str(level.price), str(level.shares)] for level in book.bids],
        "yes_asks": [[str(level.price), str(level.shares)] for level in book.asks],
        "best_bid": str(book.best_bid.price) if book.best_bid is not None else None,
        "best_ask": str(book.best_ask.price) if book.best_ask is not None else None,
        "mid": str(book.mid) if book.mid is not None else None,
        "spread_bps": str(book.spread_bps) if book.spread_bps is not None else None,
    }


def _alert_dict(alert: Any) -> dict[str, Any]:
    if isinstance(alert, dict):
        return alert
    return {
        "market_id": getattr(alert, "market_id", None),
        "kind": getattr(alert, "kind", "scanner_alert"),
        "detail": getattr(alert, "detail", str(alert)),
    }


def _snapshot_from_scan(search: Any, *, mode: str, now: str) -> dict[str, Any]:
    signals = [signal.as_dict() for signal in search.signals]
    return {
        "summary": {
            "fetched_at_utc": now,
            "feed_version": 1,
            "feed_status": "REST polling" if mode == "Live Read-Only" else "Replay",
            "markets_scanned": search.scanned_count,
            "quality_signals": len(signals),
            "markets_meeting_quality_criteria": sum(
                signal.meets_quality_criteria for signal in search.signals
            ),
            "markets_below_quality_criteria": sum(
                not signal.meets_quality_criteria for signal in search.signals
            ),
            "orders_submitted": 0,
            "mode": mode,
            "read_only": True,
            "search": search.diagnostics(),
        },
        "markets": [
            {
                "market_id": market.market_id,
                "title": market.title,
                "underlying": market.underlying,
                "category_slug": market.category_slug,
                "fee_rate_bps": str(market.fee_rate_bps) if market.fee_rate_bps is not None else None,
            }
            for market in search.markets
        ],
        "signals": signals,
        "books": {str(market_id): _book_to_dict(book) for market_id, book in search.books.items()},
        "alerts": [_alert_dict(alert) for alert in search.alerts],
    }


def _error_snapshot(message: str, *, now: str, mode: str) -> dict[str, Any]:
    return {
        "summary": {
            "error": message,
            "fetched_at_utc": now,
            "feed_version": 0,
            "feed_status": "Error",
            "markets_scanned": 0,
            "quality_signals": 0,
            "orders_submitted": 0,
            "mode": mode,
            "read_only": True,
        },
        "markets": [],
        "signals": [],
        "books": {},
        "alerts": [],
    }


def run_dashboard_simulation(
    sim_mode: str = "Deterministic",
    seed: int = 42,
    api_key: str = "",
    rest_base_url: str = "https://api.predict.fun",
    search_offset: int = 0,
    live_adapter: Any | None = None,
) -> dict[str, Any]:
    """Return one market-quality snapshot; never creates or simulates trades."""
    settings = load_settings()
    now = datetime.now(timezone.utc).isoformat()

    if sim_mode in {"Live", "Live Read-Only"}:
        from northline.adapters.predict_fun import (
            PredictFunReadOnlyAdapter,
            is_testnet_api_url,
            sanitize_api_key,
        )

        api_key = sanitize_api_key(api_key) or sanitize_api_key(
            os.environ.get(settings.api_key_env, "")
        )
        if not api_key and not is_testnet_api_url(rest_base_url):
            return _error_snapshot(
                f"Mainnet read-only scan requires {settings.api_key_env}; no request was made.",
                now=now,
                mode="Live Read-Only",
            )
        adapter = live_adapter or PredictFunReadOnlyAdapter(
            rest_base_url=rest_base_url,
            api_key=api_key,
            timeout_s=settings.request_timeout_s,
            max_requests_per_minute=settings.max_requests_per_minute,
        )
        try:
            search = scan_market_quality(
                adapter,
                engine=Engine(
                    max_staleness_ms=settings.max_staleness_ms,
                    depth_levels=settings.depth_levels,
                    target_depth_usd=settings.target_depth_usd,
                    target_spread=settings.target_spread,
                    max_spread=settings.max_spread,
                    min_balanced_depth_usd=settings.min_balanced_depth_usd,
                ),
                market_limit=settings.market_limit,
                page_size=settings.page_size,
                markets_per_cycle=settings.markets_per_cycle,
                scan_offset=search_offset,
                allowed_assets=settings.assets,
            )
            snapshot = _snapshot_from_scan(search, mode="Live Read-Only", now=now)
            summary = snapshot["summary"]
            summary["api_requests"] = getattr(adapter, "request_count", 0)
            summary["api_retries"] = getattr(adapter, "retry_count", 0)
            summary["last_request_latency_ms"] = getattr(adapter, "last_latency_ms", 0.0)
            return snapshot
        except Exception as exc:
            return _error_snapshot(f"Market feed failed: {exc}", now=now, mode="Live Read-Only")
        finally:
            if live_adapter is None:
                adapter.close()

    if sim_mode not in {"Deterministic", "Realistic faults"}:
        return _error_snapshot(
            f"Unsupported data mode: {sim_mode}",
            now=now,
            mode=sim_mode,
        )

    books, markets = _synthetic_books(seed=seed)
    if sim_mode == "Realistic faults":
        books[2] = OrderBook(
            market_id=2,
            bids=(PriceLevel(Decimal("0.60"), Decimal("100")),),
            asks=(PriceLevel(Decimal("0.55"), Decimal("100")),),
            timestamp_ms=int(time.time() * 1000),
            decimal_precision=3,
        )
        books[1] = replace(books[1], timestamp_ms=0)
    search = scan_market_quality(
        _SyntheticAdapter(books, markets),
        engine=Engine(
            max_staleness_ms=settings.max_staleness_ms,
            depth_levels=settings.depth_levels,
            target_depth_usd=settings.target_depth_usd,
            target_spread=settings.target_spread,
            max_spread=settings.max_spread,
            min_balanced_depth_usd=settings.min_balanced_depth_usd,
        ),
        market_limit=len(markets),
        page_size=max(1, len(markets)),
        markets_per_cycle=len(markets),
        allowed_assets=settings.assets,
    )
    return _snapshot_from_scan(search, mode=sim_mode, now=now)


class _SyntheticAdapter:
    """VenueAdapter-compatible in-memory snapshot source for replay only."""

    def __init__(self, books: dict[int, OrderBook], markets: dict[int, CanonicalMarket]) -> None:
        self._books = books
        self._markets = markets

    def list_markets(self, limit: int = 100) -> list[dict[str, Any]]:
        return [
            {
                "id": market.market_id,
                "title": market.title,
                "underlying": market.underlying,
                "categorySlug": market.category_slug,
                "status": "OPEN",
                "feeRateBps": str(market.fee_rate_bps),
            }
            for market in list(self._markets.values())[:limit]
        ]

    def get_orderbooks(self, market_ids: list[int]) -> dict[int, dict[str, Any]]:
        result: dict[int, dict[str, Any]] = {}
        for market_id in market_ids:
            book = self._books[market_id]
            result[market_id] = {
                "data": {
                    "marketId": market_id,
                    "bids": [[str(level.price), str(level.shares)] for level in book.bids],
                    "asks": [[str(level.price), str(level.shares)] for level in book.asks],
                    "updateTimestampMs": book.timestamp_ms,
                    "decimalPrecision": book.decimal_precision,
                }
            }
        return result
