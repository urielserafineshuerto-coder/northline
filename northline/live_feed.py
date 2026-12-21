"""Cached, read-only market-hunter feed with bounded signal/price history."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from northline.adapters.predict_fun import PredictFunReadOnlyAdapter
from northline.config import load_settings
from northline.dashboard_data import run_dashboard_simulation

MAX_PRICE_HISTORY_MARKETS = 100
MAX_PRICE_HISTORY_POINTS_PER_MARKET = 240


class MarketHunterFeed:
    """Per-session REST feed. It has no order, paper-fill, or risk interface."""

    def __init__(
        self,
        api_key: str = "",
        rest_base_url: str = "https://api.predict.fun",
        ttl_s: float = 5.0,
    ) -> None:
        if ttl_s < 0:
            raise ValueError("ttl_s must be non-negative")
        self.api_key = api_key
        self.rest_base_url = rest_base_url
        self.ttl_s = ttl_s
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at = 0.0
        self._version = 0
        self._scan_offset = 0
        self._closed = False
        self._price_history: OrderedDict[str, deque[dict[str, Any]]] = OrderedDict()
        self._signal_history: dict[str, dict[str, Any]] = {}
        settings = load_settings()
        self._max_staleness_ms = settings.max_staleness_ms
        self._adapter = PredictFunReadOnlyAdapter(
            rest_base_url=rest_base_url,
            api_key=api_key,
            timeout_s=settings.request_timeout_s,
            max_requests_per_minute=settings.max_requests_per_minute,
        )

    def get_latest_snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if self._closed:
                raise RuntimeError("market hunter feed is closed")
            if self._cached is not None and now - self._cached_at < self.ttl_s:
                return self._cached

        with self._refresh_lock:
            now = time.monotonic()
            with self._lock:
                if self._closed:
                    raise RuntimeError("market hunter feed is closed")
                if self._cached is not None and now - self._cached_at < self.ttl_s:
                    return self._cached

            requests_before = self._adapter.request_count
            retries_before = self._adapter.retry_count
            started = time.perf_counter()
            snapshot = run_dashboard_simulation(
                sim_mode="Live Read-Only",
                api_key=self.api_key,
                rest_base_url=self.rest_base_url,
                live_adapter=self._adapter,
                search_offset=self._scan_offset,
            )
            summary = snapshot.get("summary", {})
            elapsed_ms = (time.perf_counter() - started) * 1000
            if isinstance(summary, dict):
                summary["fetch_elapsed_ms"] = round(elapsed_ms, 2)
                summary["api_requests"] = self._adapter.request_count - requests_before
                summary["api_retries"] = self._adapter.retry_count - retries_before
                summary["last_request_latency_ms"] = round(self._adapter.last_latency_ms, 2)

            with self._lock:
                if self._closed:
                    raise RuntimeError("market hunter feed is closed")
                self._version += 1
                summary = snapshot.setdefault("summary", {})
                search_info = summary.get("search") if isinstance(summary, dict) else None
                next_offset = search_info.get("next_scan_offset") if isinstance(search_info, dict) else None
                if type(next_offset) is int and next_offset >= 0:
                    self._scan_offset = next_offset
                if isinstance(summary, dict):
                    summary["feed_version"] = self._version
                fetched_at = summary.get("fetched_at_utc", "") if isinstance(summary, dict) else ""
                metadata = {
                    str(market.get("market_id")): market
                    for market in snapshot.get("markets", [])
                    if isinstance(market, dict)
                }

                books = snapshot.get("books", {})
                if isinstance(books, dict):
                    for market_id, book in books.items():
                        if not isinstance(book, dict) or book.get("mid") is None:
                            continue
                        stamp = book.get("timestamp_ms")
                        if (
                            isinstance(stamp, bool)
                            or not isinstance(stamp, int)
                            or stamp <= 0
                            or abs(int(time.time() * 1000) - stamp) > self._max_staleness_ms
                        ):
                            continue
                        try:
                            mid = Decimal(str(book["mid"]))
                        except Exception:
                            continue
                        if not mid.is_finite():
                            continue

                        def quote_value(key: str) -> str | None:
                            raw = book.get(key)
                            if raw is None:
                                return None
                            try:
                                quote = Decimal(str(raw))
                            except Exception:
                                return None
                            return str(quote) if quote.is_finite() else None

                        best_bid = quote_value("best_bid")
                        best_ask = quote_value("best_ask")
                        history_key = str(market_id)
                        history = self._price_history.get(history_key)
                        if history is None:
                            history = deque(maxlen=MAX_PRICE_HISTORY_POINTS_PER_MARKET)
                            self._price_history[history_key] = history
                        else:
                            self._price_history.move_to_end(history_key)
                        item = metadata.get(history_key, {})
                        history.append({
                            "timestamp_utc": datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).isoformat(),
                            "market_id": history_key,
                            "best_bid": best_bid,
                            "mid": str(mid),
                            "best_ask": best_ask,
                            "underlying": item.get("underlying", ""),
                            "category_slug": item.get("category_slug", ""),
                        })
                        if len(self._price_history) > MAX_PRICE_HISTORY_MARKETS:
                            self._price_history.popitem(last=False)

                signals = snapshot.get("signals", [])
                if isinstance(signals, list):
                    for signal in signals:
                        if not isinstance(signal, dict):
                            continue
                        signal_id = str(signal.get("signal_id", ""))
                        if not signal_id:
                            continue
                        self._signal_history[signal_id] = {
                            **signal,
                            "last_seen_at_utc": fetched_at,
                            "_last_seen_monotonic": now,
                        }
                self._signal_history = {
                    key: signal for key, signal in self._signal_history.items()
                    if now - float(signal.get("_last_seen_monotonic", now)) <= 3600.0
                }
                snapshot["price_history"] = [
                    point for history in self._price_history.values() for point in history
                ]
                snapshot["signal_history"] = [
                    {
                        **{key: value for key, value in signal.items() if key != "_last_seen_monotonic"},
                        "scan_state": "current" if signal.get("last_seen_at_utc") == fetched_at else "previous scan",
                    }
                    for signal in sorted(
                        self._signal_history.values(),
                        key=lambda item: float(item.get("_last_seen_monotonic", 0)),
                        reverse=True,
                    )
                ]
                self._cached = snapshot
                self._cached_at = time.monotonic()
                return snapshot

    def invalidate(self) -> None:
        """Force the next read to refresh the snapshot."""
        with self._lock:
            if not self._closed:
                self._cached_at = float("-inf")

    def close(self) -> None:
        with self._refresh_lock:
            with self._lock:
                if self._closed:
                    return
                self._closed = True
                self._cached = None
                self._price_history.clear()
                self._signal_history.clear()
            self._adapter.close()
