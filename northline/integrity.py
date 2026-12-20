"""Order-book integrity diagnostics for the read-only market-quality scanner."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from northline.orderbook import OrderBook, validate_book


@dataclass(frozen=True)
class IntegrityAlert:
    market_id: int
    kind: str
    detail: str


def scan_integrity(
    books: dict[int, OrderBook],
    *,
    now_ms: int = 0,
    max_staleness_ms: float = 2500.0,
    **kwargs: Any,
) -> list[IntegrityAlert]:
    """Flag invalid, crossed, stale, or one-sided books; never emits a trade signal."""
    del kwargs
    alerts: list[IntegrityAlert] = []
    if not now_ms:
        now_ms = int(time.time() * 1000)
    for market_id, book in sorted(books.items()):
        try:
            validate_book(book)
        except Exception as exc:
            kind = "crossed" if "Crossed book" in str(exc) else "invalid_book"
            alerts.append(IntegrityAlert(market_id, kind, str(exc)))
            continue
        if not book.bids or not book.asks:
            alerts.append(IntegrityAlert(market_id, "one_sided", "Missing bid or ask side"))
            continue
        if book.timestamp_ms <= 0:
            alerts.append(IntegrityAlert(market_id, "stale", "Missing venue book update timestamp"))
            continue
        age = abs(now_ms - book.timestamp_ms)
        if age > max_staleness_ms:
            alerts.append(IntegrityAlert(
                market_id,
                "stale",
                f"Venue book age/skew {age}ms exceeds {max_staleness_ms}ms",
            ))
    return alerts
