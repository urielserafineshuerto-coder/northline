"""Market-quality engine for non-directional opportunity discovery."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from northline.canonical import CanonicalMarket
from northline.market_quality import MarketQualitySignal, build_market_quality_signal
from northline.orderbook import OrderBook, validate_book
from northline.integrity import IntegrityAlert, scan_integrity


@dataclass
class EngineResult:
    signals: list[MarketQualitySignal]
    alerts: list[Any] = field(default_factory=list)


class Engine:
    """Scores fresh, valid books by spread, two-sided depth, and freshness."""

    def __init__(
        self,
        *,
        max_staleness_ms: float = 2500.0,
        depth_levels: int = 3,
        target_depth_usd: Decimal = Decimal("100"),
        target_spread: Decimal = Decimal("0.10"),
        max_spread: Decimal | None = None,
        min_balanced_depth_usd: Decimal | None = None,
    ) -> None:
        max_age = Decimal(str(max_staleness_ms))
        target_depth = Decimal(str(target_depth_usd))
        spread_target = Decimal(str(target_spread))
        if not max_age.is_finite() or max_age <= 0:
            raise ValueError("max_staleness_ms must be finite and positive")
        if depth_levels <= 0 or not target_depth.is_finite() or target_depth <= 0:
            raise ValueError("depth_levels and target_depth_usd must be positive")
        if not spread_target.is_finite() or spread_target <= 0:
            raise ValueError("target_spread must be finite and positive")
        spread_limit = Decimal(str(max_spread)) if max_spread is not None else spread_target
        depth_floor = (
            Decimal(str(min_balanced_depth_usd))
            if min_balanced_depth_usd is not None
            else target_depth
        )
        if not spread_limit.is_finite() or spread_limit <= 0:
            raise ValueError("max_spread must be finite and positive")
        if not depth_floor.is_finite() or depth_floor <= 0:
            raise ValueError("min_balanced_depth_usd must be finite and positive")
        self.max_staleness_ms = max_staleness_ms
        self.depth_levels = depth_levels
        self.target_depth_usd = target_depth
        self.target_spread = spread_target
        self.max_spread = spread_limit
        self.min_balanced_depth_usd = depth_floor

    def scan_once(
        self,
        books: dict[int, OrderBook],
        markets: dict[int, CanonicalMarket] | None = None,
    ) -> EngineResult:
        """Build non-directional quality signals from the provided snapshots."""
        now_ms = int(time.time() * 1000)
        alerts: list[Any] = []
        signals: list[MarketQualitySignal] = []
        # Keep integrity alerts visible, but these do not generate trade candidates.
        alerts.extend(scan_integrity(
            books,
            now_ms=now_ms,
            max_staleness_ms=self.max_staleness_ms,
        ))

        for market_id, book in books.items():
            market = (markets or {}).get(market_id)
            if market is None:
                alerts.append(IntegrityAlert(
                    market_id,
                    "market_unknown",
                    "Structured market metadata missing; quality signal omitted",
                ))
                continue
            if market.market_id != market_id or market.market_id <= 0:
                alerts.append(IntegrityAlert(
                    market_id,
                    "market_id_mismatch",
                    "Book ID does not match canonical market metadata",
                ))
                continue
            if not market.underlying.strip():
                alerts.append(IntegrityAlert(
                    market_id,
                    "asset_unclassified",
                    "No structured underlying asset; market quality signal omitted",
                ))
                continue
            try:
                validate_book(book)
            except (ValueError, ArithmeticError):
                continue  # already reported once by scan_integrity above
            try:
                if book.timestamp_ms <= 0 or abs(now_ms - book.timestamp_ms) > self.max_staleness_ms:
                    continue
                signals.append(build_market_quality_signal(
                    market,
                    book,
                    now_ms=now_ms,
                    max_staleness_ms=self.max_staleness_ms,
                    depth_levels=self.depth_levels,
                    target_depth_usd=self.target_depth_usd,
                    target_spread=self.target_spread,
                    max_spread=self.max_spread,
                    min_balanced_depth_usd=self.min_balanced_depth_usd,
                ))
            except (ValueError, ArithmeticError) as exc:
                alerts.append(IntegrityAlert(market_id, "invalid_book", str(exc)))

        signals.sort(
            key=lambda signal: (
                -signal.quality_score,
                signal.spread if signal.spread is not None else Decimal("Infinity"),
                -signal.balanced_depth_usd,
                signal.book_age_ms,
                signal.market_id,
            )
        )
        return EngineResult(signals=signals, alerts=alerts)

    async def scan_async(
        self,
        books: dict[int, OrderBook],
        markets: dict[int, CanonicalMarket] | None = None,
    ) -> EngineResult:
        """Run quality scoring off the event loop."""
        return await asyncio.to_thread(self.scan_once, books, markets)


async def run_engine_async(
    books: dict[int, OrderBook],
    markets: dict[int, CanonicalMarket] | None = None,
    **kwargs: Any,
) -> EngineResult:
    engine = Engine(**kwargs)
    return await engine.scan_async(books, markets)
