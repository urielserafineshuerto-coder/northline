"""Live read-only REST feed with cached snapshots and rotating scan history.

A UI refresh never holds the small state lock during network work. A separate
single-flight lock prevents duplicate concurrent scans while allowing readers
to receive a fresh cache immediately.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from decimal import Decimal
from typing import Any

from northline.adapters.predict_fun import PredictFunReadOnlyAdapter
from northline.config import load_settings
from northline.dashboard_data import run_dashboard_simulation


class LiveArbitrageFeed:
    def __init__(
        self,
        api_key: str = "",
        rest_base_url: str = "https://api.predict.fun",
        paper_capital_usd: float | Decimal = 300,
        ttl_s: float = 30.0,
        dry_run: bool = False,
    ) -> None:
        if ttl_s < 0:
            raise ValueError("ttl_s must be non-negative")
        self.api_key = api_key
        self.rest_base_url = rest_base_url
        self.paper_capital_usd = paper_capital_usd
        self.ttl_s = ttl_s
        self.dry_run = bool(dry_run)
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at = 0.0
        self._version = 0
        self._scan_offset = 0
        self._price_history: dict[str, deque[dict[str, Any]]] = {}
        settings = load_settings()
        self._adapter = PredictFunReadOnlyAdapter(
            rest_base_url=rest_base_url,
            api_key=api_key,
            timeout_s=settings.request_timeout_s,
            max_requests_per_minute=settings.max_requests_per_minute,
        )
        self._recent_opportunities: dict[str, dict[str, Any]] = {}
        self._closed = False

    def get_latest_snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if self._closed:
                raise RuntimeError("live feed is closed")
            if self._cached is not None and now - self._cached_at < self.ttl_s:
                return self._cached

        # Coalesce simultaneous UI refreshes; do not hold the state lock while
        # the venue request, API retries, or parser/engine work is happening.
        with self._refresh_lock:
            now = time.monotonic()
            with self._lock:
                if self._closed:
                    raise RuntimeError("live feed is closed")
                if self._cached is not None and now - self._cached_at < self.ttl_s:
                    return self._cached
                scan_offset = self._scan_offset

            started = time.perf_counter()
            requests_before = self._adapter.request_count
            retries_before = self._adapter.retry_count
            snapshot = run_dashboard_simulation(
                sim_mode="Live Dry Run" if self.dry_run else "Live Read-Only",
                seed=42,
                api_key=self.api_key,
                rest_base_url=self.rest_base_url,
                paper_capital_usd=self.paper_capital_usd,
                search_offset=scan_offset,
                live_adapter=self._adapter,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            summary = snapshot.get("summary", {})
            if isinstance(summary, dict):
                summary["fetch_elapsed_ms"] = round(elapsed_ms, 2)
                summary["api_requests"] = self._adapter.request_count - requests_before
                summary["api_retries"] = self._adapter.retry_count - retries_before
                summary["last_request_latency_ms"] = round(self._adapter.last_latency_ms, 2)

            with self._lock:
                if self._closed:
                    raise RuntimeError("live feed is closed")
                self._version += 1
                summary = snapshot.get("summary", {})
                search = summary.get("search", {}) if isinstance(summary, dict) else {}
                if isinstance(search, dict) and isinstance(search.get("next_scan_offset"), int):
                    self._scan_offset = search["next_scan_offset"]
                if isinstance(summary, dict):
                    summary["feed_version"] = self._version
                books = snapshot.get("books", {}) if isinstance(snapshot, dict) else {}
                fetched_at = summary.get("fetched_at_utc", "") if isinstance(summary, dict) else ""
                market_metadata = {
                    str(market.get("market_id")): market
                    for market in snapshot.get("markets", [])
                    if isinstance(market, dict)
                } if isinstance(snapshot.get("markets"), list) else {}
                if isinstance(books, dict):
                    for market_id, book in books.items():
                        if not isinstance(book, dict) or book.get("mid") is None:
                            continue
                        try:
                            mid = Decimal(str(book["mid"]))
                        except Exception:
                            continue
                        if not mid.is_finite():
                            continue
                        history = self._price_history.setdefault(str(market_id), deque(maxlen=240))
                        metadata = market_metadata.get(str(market_id), {})
                        history.append({
                            "timestamp_utc": fetched_at,
                            "market_id": str(market_id),
                            "mid": str(mid),
                            "underlying": metadata.get("underlying", ""),
                            "category_slug": metadata.get("category_slug", ""),
                        })
                snapshot["price_history"] = [
                    point for series in self._price_history.values() for point in series
                ]
                current_opportunities = snapshot.get("opportunities", [])
                if isinstance(current_opportunities, list):
                    for opportunity in current_opportunities:
                        if not isinstance(opportunity, dict):
                            continue
                        opportunity_id = str(opportunity.get("opportunity_id", ""))
                        if not opportunity_id:
                            continue
                        market_categories = [
                            str(market_metadata.get(str(mid), {}).get("category_slug", ""))
                            or ("crypto" if str(market_metadata.get(str(mid), {}).get("underlying", "")).upper() == "BNB" else "")
                            for mid in opportunity.get("market_ids", [])
                        ]
                        self._recent_opportunities[opportunity_id] = {
                            **opportunity,
                            "market_categories": market_categories,
                            "last_seen_at_utc": fetched_at,
                            "_last_seen_monotonic": now,
                        }
                self._recent_opportunities = {
                    key: value for key, value in self._recent_opportunities.items()
                    if now - float(value.get("_last_seen_monotonic", now)) <= 3600.0
                }
                snapshot["opportunity_history"] = [
                    {
                        **{k: v for k, v in value.items() if k != "_last_seen_monotonic"},
                        "scan_state": "current" if value.get("last_seen_at_utc") == fetched_at else "previous scan",
                    }
                    for value in sorted(
                        self._recent_opportunities.values(),
                        key=lambda item: float(item.get("_last_seen_monotonic", 0)),
                        reverse=True,
                    )
                ]
                self._cached = snapshot
                self._cached_at = time.monotonic()
                return snapshot

    def close(self) -> None:
        with self._refresh_lock:
            with self._lock:
                if self._closed:
                    return
                self._closed = True
                self._cached = None
                self._price_history.clear()
                self._recent_opportunities.clear()
            self._adapter.close()
