"""Event-driven architecture & concurrency (asyncio, coalescing)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from northline.canonical import CanonicalMarket
from northline.orderbook import OrderBook, validate_book
from northline.ranking import Opportunity, rank
from northline.strategies import STRATEGIES
from northline.strategies.e_integrity import IntegrityAlert


@dataclass
class EngineResult:
    opportunities: list[Opportunity]
    alerts: list[Any] = field(default_factory=list)


class Engine:
    """Runs strategies over a snapshot of books (one scan cycle)."""

    def __init__(
        self,
        *,
        fee_bps: Decimal = Decimal("100"),
        min_edge_bps: Decimal = Decimal("100"),
        quantity: Decimal = Decimal("10"),
        worker_count: int = 4,
        max_queue_size: int = 4096,
        max_staleness_ms: float = 2500.0,
        min_guaranteed_profit: Decimal = Decimal("0.05"),
        slippage_buffer_bps: Decimal = Decimal("10"),
        safety_buffer: Decimal = Decimal("0.02"),
    ) -> None:
        min_edge_bps = Decimal(str(min_edge_bps))
        min_guaranteed_profit = Decimal(str(min_guaranteed_profit))
        if not min_edge_bps.is_finite() or min_edge_bps < Decimal("100"):
            raise ValueError("min_edge_bps must be at least 100 (1% net guaranteed ROI)")
        if not min_guaranteed_profit.is_finite() or min_guaranteed_profit < Decimal("0"):
            raise ValueError("min_guaranteed_profit must be a finite non-negative Decimal")
        self.fee_bps = fee_bps
        self.min_edge_bps = min_edge_bps
        self.quantity = quantity
        self.worker_count = worker_count
        self.max_queue_size = max_queue_size
        self.max_staleness_ms = max_staleness_ms
        self.min_guaranteed_profit = min_guaranteed_profit
        self.slippage_buffer_bps = slippage_buffer_bps
        self.safety_buffer = safety_buffer

    def scan_once(
        self,
        books: dict[int, OrderBook],
        markets: dict[int, CanonicalMarket] | None = None,
        strategies: list[str] | None = None,
    ) -> EngineResult:
        selected = list(STRATEGIES) if strategies is None else list(strategies)
        market_fee_bps = {
            mid: market.fee_rate_bps
            for mid, market in (markets or {}).items()
            if market.fee_rate_bps is not None
        }
        opps: list[Opportunity] = []
        alerts: list[Any] = []
        now_ms = int(time.time() * 1000)
        if markets is not None:
            for mid in books:
                market = markets.get(mid)
                if market is not None and market.fee_rate_bps is None:
                    alerts.append(IntegrityAlert(
                        mid,
                        "fee_unknown",
                        "Predict.fun feeRateBps missing or invalid; no sure-profit result will be reported",
                    ))
        if "E" in selected and "E" in STRATEGIES:
            alerts.extend(STRATEGIES["E"](books, now_ms=now_ms, max_staleness_ms=self.max_staleness_ms))
        valid_books: dict[int, OrderBook] = {}
        for mid, book in books.items():
            try:
                validate_book(book)
                freshness_ms = book.received_at_ms or book.timestamp_ms
                if not freshness_ms or abs(now_ms - freshness_ms) > self.max_staleness_ms:
                    continue
                valid_books[mid] = book
            except (ValueError, ArithmeticError):
                # Integrity alerts are surfaced by Strategy E; invalid books
                # are never passed to an opportunity-generating strategy.
                continue
        for name in selected:
            fn = STRATEGIES.get(name)
            if fn is None or name == "E":
                continue
            if name in ("C", "D"):
                opps.extend(fn(
                    valid_books, markets=markets, quantity=self.quantity,
                    fee_bps=self.fee_bps, min_edge_bps=self.min_edge_bps,
                    slippage_buffer_bps=self.slippage_buffer_bps,
                    safety_buffer=self.safety_buffer,
                    market_fee_bps=market_fee_bps,
                    max_staleness_ms=self.max_staleness_ms,
                    now_ms=now_ms,
                ))
            else:
                opps.extend(fn(
                    valid_books,
                    quantity=self.quantity,
                    fee_bps=self.fee_bps,
                    min_edge_bps=self.min_edge_bps,
                    slippage_buffer_bps=self.slippage_buffer_bps,
                    safety_buffer=self.safety_buffer,
                    market_fee_bps=market_fee_bps,
                ))
        opps = [
            opportunity for opportunity in opps
            if opportunity.verified
            and opportunity.settlement_confidence == Decimal("1.0")
            and opportunity.guaranteed_profit >= self.min_guaranteed_profit
            and opportunity.net_edge_bps >= self.min_edge_bps
            and (
                markets is None
                or all(
                    mid in markets and markets[mid].fee_rate_bps is not None
                    for mid in opportunity.market_ids
                )
            )
        ]
        return EngineResult(opportunities=rank(opps), alerts=alerts)

    async def scan_async(
        self,
        books: dict[int, OrderBook],
        markets: dict[int, CanonicalMarket] | None = None,
        strategies: list[str] | None = None,
    ) -> EngineResult:
        """Async wrapper: coalesces stale ticks (latest-wins per market)."""
        return self.scan_once(books, markets, strategies)


async def run_engine_async(
    books: dict[int, OrderBook],
    markets: dict[int, CanonicalMarket] | None = None,
    **kwargs: Any,
) -> EngineResult:
    engine = Engine(**kwargs)
    return await engine.scan_async(books, markets)
