"""Read-only Predict.fun REST adapter with pooling, pagination, and retries.

This module intentionally contains no signing, wallet, order submission,
cancellation, or fund-movement code. All requests stay on allowlisted
Predict.fun HTTPS hosts and API keys are sent only in the x-api-key header.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

_TESTNET_API_HOSTS = frozenset({"api-testnet.predict.fun", "testnet-api.predict.fun"})
_ALLOWED_API_HOSTS = {"api.predict.fun", *_TESTNET_API_HOSTS}
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_MARKETS_PER_DISCOVERY = 10_000
MAX_MARKET_PAGE_SIZE = 100
MAX_ORDERBOOK_BATCH_SIZE = 100


def is_testnet_api_url(url: str) -> bool:
    """Return whether an allowlisted REST URL targets a Testnet API host."""
    return urlparse(url).hostname in _TESTNET_API_HOSTS


def _validate_api_url(url: str) -> str:
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _ALLOWED_API_HOSTS
        or parsed.port not in (None, 443)
        or parsed.path not in ("", "/")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Predict.fun adapter URL must use an allowlisted HTTPS Predict.fun API host")
    return url.rstrip("/")


def _validate_api_path(path: str) -> str:
    parsed = urlparse(path)
    if (
        not path.startswith("/") or path.startswith("//") or parsed.scheme or parsed.netloc
        or parsed.query or parsed.fragment or ".." in path.split("/")
    ):
        raise ValueError("Predict.fun endpoint paths must be relative absolute-paths")
    return path


def sanitize_api_key(value: Any) -> str:
    """Strip whitespace and an optional non-empty Bearer token prefix."""
    if not value:
        return ""
    text = str(value).strip()
    parts = text.split(None, 1)
    if parts and parts[0].casefold() == "bearer":
        return parts[1].strip() if len(parts) == 2 else ""
    return text


class VenueAdapter:
    """Read-only venue interface."""

    supports_concurrent_orderbook_batches = False

    def list_markets(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_orderbooks(self, market_ids: list[int]) -> dict[int, dict[str, Any]]:
        return {market_id: self.get_orderbook(market_id) for market_id in market_ids}

    def get_orderbook(self, market_id: int) -> dict[str, Any]:
        raise NotImplementedError


class PredictFunReadOnlyAdapter(VenueAdapter):
    supports_concurrent_orderbook_batches = True

    def __init__(
        self,
        rest_base_url: str = "https://api.predict.fun",
        api_key: str = "",
        markets_path: str = "/v1/markets",
        orderbook_path_template: str = "/v1/markets/{market_id}/orderbook",
        timeout_s: float = 5.0,
        max_requests_per_minute: int = 120,
        market_cache_ttl_s: float = 60.0,
        retry_attempts: int = 2,
    ) -> None:
        self.rest_base_url = _validate_api_url(rest_base_url)
        configured_key = sanitize_api_key(api_key) or sanitize_api_key(
            os.environ.get("PREDICT_FUN_API_KEY", "")
        )
        # Predict documents Testnet REST as keyless; never forward a Mainnet
        # session/environment key to Testnet, where it may be rejected.
        self.api_key = "" if is_testnet_api_url(self.rest_base_url) else configured_key
        self.markets_path = _validate_api_path(markets_path)
        self.orderbook_path_template = _validate_api_path(orderbook_path_template)
        if timeout_s <= 0 or not 0 <= retry_attempts <= 5:
            raise ValueError("timeout_s must be positive and retry_attempts must be in [0, 5]")
        if max_requests_per_minute <= 0:
            raise ValueError("max_requests_per_minute must be positive")
        self.timeout_s = timeout_s
        self.max_requests_per_minute = max_requests_per_minute
        self.market_cache_ttl_s = max(0.0, market_cache_ttl_s)
        self.retry_attempts = retry_attempts

        # Keep-alive/pooling removes repeated TLS handshakes across scan cycles.
        self._session = requests.Session()
        self._session.mount("https://", HTTPAdapter(pool_connections=8, pool_maxsize=8, max_retries=0))
        self._owner_thread_id = threading.get_ident()
        self._metrics_lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._next_request_at = 0.0
        self._market_cache: list[dict[str, Any]] | None = None
        self._market_cache_at = 0.0
        self._market_cache_truncated = False
        self._market_cache_signature: tuple[int, int] | None = None
        self.request_count = 0
        self.retry_count = 0
        self.last_latency_ms = 0.0

    @property
    def market_cache_truncated(self) -> bool:
        """True when the last directory crawl stopped at the cap with more markets available."""
        return self._market_cache_truncated

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _request_session(self) -> tuple[requests.Session, bool]:
        """Use the pooled owner session or an isolated session on worker threads."""
        if threading.get_ident() == self._owner_thread_id:
            return self._session, False
        session = requests.Session()
        session.mount("https://", HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=0))
        return session, True

    def _throttle(self) -> None:
        interval = 60.0 / self.max_requests_per_minute
        with self._rate_lock:
            now = time.monotonic()
            slot = max(now, self._next_request_at)
            self._next_request_at = slot + interval
        delay = slot - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    @staticmethod
    def _retry_delay(response: requests.Response | None, attempt: int) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(60.0, max(0.0, float(retry_after)))
                except ValueError:
                    pass
            # Predict documents RateLimit-Reset (seconds until the window
            # resets), not Retry-After, on 429 responses.
            reset_after = response.headers.get("RateLimit-Reset")
            if reset_after:
                try:
                    return min(60.0, max(0.0, float(reset_after)))
                except ValueError:
                    pass
        return min(2.0, 0.25 * (2 ** attempt))

    def _get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_API_HOSTS:
            raise ValueError("Refusing request to non-allowlisted Predict.fun host")
        session, close_session = self._request_session()
        last_error: Exception | None = None
        try:
            for attempt in range(self.retry_attempts + 1):
                self._throttle()
                started = time.perf_counter()
                response: requests.Response | None = None
                try:
                    response = session.get(
                        url, headers=self._headers(), params=params,
                        timeout=self.timeout_s, allow_redirects=False,
                    )
                    with self._metrics_lock:
                        self.request_count += 1
                    status_code = getattr(response, "status_code", 200)
                    if 300 <= status_code < 400:
                        raise RuntimeError("Predict.fun read request returned an unexpected redirect")
                    if status_code in _RETRYABLE_STATUS and attempt < self.retry_attempts:
                        with self._metrics_lock:
                            self.retry_count += 1
                        delay = self._retry_delay(response, attempt)
                        response.close()
                        if delay:
                            time.sleep(delay)
                        continue
                    response.raise_for_status()
                    data = response.json()
                    if isinstance(data, dict):
                        if data.get("success") is False:
                            error_code = str(data.get("error", data.get("code", "api_error")))
                            raise RuntimeError(f"Predict.fun API rejected the read request: {error_code}")
                        return data
                    return {"data": data}
                except (requests.Timeout, requests.ConnectionError) as exc:
                    last_error = exc
                    if attempt >= self.retry_attempts:
                        raise
                    with self._metrics_lock:
                        self.retry_count += 1
                    time.sleep(self._retry_delay(response, attempt))
                finally:
                    with self._metrics_lock:
                        self.last_latency_ms = (time.perf_counter() - started) * 1000
            if last_error is not None:
                raise last_error
            raise RuntimeError("Predict.fun request ended without a response")
        finally:
            if close_session:
                session.close()

    @staticmethod
    def _extract_market_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
        data = payload.get("data", payload)
        if isinstance(data, list):
            return [row for row in data if isinstance(row, dict)]
        if isinstance(data, dict):
            for key in ("markets", "items", "results"):
                rows = data.get(key)
                if isinstance(rows, list):
                    return [row for row in rows if isinstance(row, dict)]
        return []

    def _list_market_page(
        self, limit: int, cursor: str | None = None, status: str | None = "OPEN"
    ) -> tuple[list[dict[str, Any]], str | None]:
        # Predict's documented market-list API is cursor paginated: first/after.
        params: dict[str, Any] = {"first": min(limit, MAX_MARKET_PAGE_SIZE)}
        if cursor:
            params["after"] = cursor
        if status:
            params["status"] = status
        payload = self._get(f"{self.rest_base_url}{self.markets_path}", params)
        next_cursor = payload.get("cursor")
        if next_cursor is None and isinstance(payload.get("data"), dict):
            next_cursor = payload["data"].get("cursor")
        return self._extract_market_rows(payload), str(next_cursor) if next_cursor else None

    def list_markets(
        self,
        limit: int = 100,
        offset: int = 0,
        *,
        cursor: str | None = None,
        status: str | None = "OPEN",
    ) -> list[dict[str, Any]]:
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative")
        if offset:
            raise ValueError("Predict.fun market pagination uses cursor/after, not offset")
        rows, _ = self._list_market_page(min(limit, MAX_MARKET_PAGE_SIZE), cursor, status)
        return rows

    def list_all_markets(
        self,
        *,
        max_markets: int = 1000,
        page_size: int = 100,
        force_refresh: bool = False,
    ) -> list[dict[str, Any]]:
        """Paginate the REST market directory, caching it briefly per session.

        Uses Predict's documented cursor pagination (``first``/``after``).
        A hard cap prevents accidental unbounded crawls;
        ``market_cache_truncated`` tells callers when that cap was reached
        while another cursor remained.
        """
        if not 1 <= max_markets <= MAX_MARKETS_PER_DISCOVERY:
            raise ValueError(f"max_markets must be between 1 and {MAX_MARKETS_PER_DISCOVERY}")
        if not 1 <= page_size <= MAX_MARKET_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {MAX_MARKET_PAGE_SIZE}")
        now = time.monotonic()
        if (
            not force_refresh
            and self._market_cache is not None
            and self._market_cache_signature == (max_markets, page_size)
            and now - self._market_cache_at < self.market_cache_ttl_s
        ):
            return list(self._market_cache)

        rows: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_cursors: set[str] = set()
        cursor: str | None = None
        more_available = False
        self._market_cache_truncated = False
        while len(rows) < max_markets:
            limit = min(page_size, max_markets - len(rows), MAX_MARKET_PAGE_SIZE)
            page, next_cursor = self._list_market_page(limit, cursor, status="OPEN")
            added = 0
            for position, row in enumerate(page):
                market_id = str(row.get("id", row.get("marketId", "")))
                if not market_id:
                    raise ValueError("Predict.fun market page contains a row without an ID")
                if market_id not in seen_ids:
                    seen_ids.add(market_id)
                    rows.append(row)
                    added += 1
                    if len(rows) >= max_markets:
                        # Rows left unread on this page also mean more markets exist.
                        more_available = position + 1 < len(page)
                        break
            if page and added == 0 and next_cursor:
                raise RuntimeError("Predict.fun market pagination returned no new market IDs")
            if not next_cursor:
                break
            if next_cursor in seen_cursors:
                raise RuntimeError("Predict.fun market pagination returned a repeated cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            more_available = more_available or len(rows) >= max_markets
        # Only the final page's cursor says whether the venue has more markets.
        self._market_cache_truncated = more_available

        self._market_cache = rows
        self._market_cache_signature = (max_markets, page_size)
        self._market_cache_at = time.monotonic()
        return list(rows)

    def get_orderbook(self, market_id: int) -> dict[str, Any]:
        if isinstance(market_id, bool) or not isinstance(market_id, int) or market_id <= 0:
            raise ValueError("market_id must be a positive integer")
        path = self.orderbook_path_template.format(market_id=market_id)
        return self._get(f"{self.rest_base_url}{path}")

    def get_orderbooks(self, market_ids: list[int]) -> dict[int, dict[str, Any]]:
        """Fetch up to 100 full snapshots in one documented read-only call."""
        if len(market_ids) > MAX_ORDERBOOK_BATCH_SIZE:
            raise ValueError(
                f"Predict.fun batch orderbooks support at most {MAX_ORDERBOOK_BATCH_SIZE} market IDs"
            )
        if any(isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0 for mid in market_ids):
            raise ValueError("market_ids must contain positive integers")
        if not market_ids:
            return {}
        if len(set(market_ids)) != len(market_ids):
            raise ValueError("market_ids must not contain duplicates")
        payload = self._get(
            f"{self.rest_base_url}/v1/markets/orderbooks",
            {"ids": ",".join(str(mid) for mid in market_ids)},
        )
        data = payload.get("data", [])
        if isinstance(data, dict):
            data = data.get("orderbooks", data.get("items", []))
        if not isinstance(data, list):
            raise ValueError("Predict.fun returned an invalid batched orderbook response")
        books: dict[int, dict[str, Any]] = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            try:
                market_id = int(item.get("marketId", item.get("market_id")))
            except (TypeError, ValueError):
                continue
            if market_id in market_ids:
                books[market_id] = {"data": item}
        return books

    def close(self) -> None:
        self._session.close()
