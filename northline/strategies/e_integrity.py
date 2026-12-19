"""Strategy E — Same-Market Integrity Monitoring.

Flags crossed, stale, or one-sided books. Never emits a tradeable
opportunity; it emits integrity alerts for the dashboard/risk layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import time
from typing import Any

from northline.orderbook import OrderBook, validate_book

ZERO = Decimal("0")


@dataclass(frozen=True)
class IntegrityAlert:
    market_id: int
    kind: str  # "crossed" | "one_sided" | "ok"
    detail: str


def scan(
    books: dict[int, OrderBook],
    *,
    now_ms: int = 0,
    max_staleness_ms: float = 2500.0,
    **kwargs: Any,
) -> list[IntegrityAlert]:
    alerts: list[IntegrityAlert] = []
    if not now_ms:
        now_ms = int(time.time() * 1000)
    for mid, book in sorted(books.items()):
        try:
            validate_book(book)
        except Exception as exc:
            kind = "crossed" if "Crossed book" in str(exc) else "invalid_book"
            alerts.append(IntegrityAlert(mid, kind, str(exc)))
            continue
        if not book.bids or not book.asks:
            alerts.append(IntegrityAlert(mid, "one_sided", "Missing bid or ask side"))
            continue
        freshness_ms = book.received_at_ms or book.timestamp_ms
        age = abs(now_ms - freshness_ms) if freshness_ms else float("inf")
        if age > max_staleness_ms:
            detail = "Missing book receive timestamp" if not freshness_ms else f"Snapshot age/skew {age}ms exceeds {max_staleness_ms}ms"
            alerts.append(IntegrityAlert(mid, "stale", detail))
    return alerts
