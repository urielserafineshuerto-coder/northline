"""Historical store, causal replay & benchmarks (deterministic)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from northline.engine import Engine
from northline.orderbook import OrderBook

ZERO = Decimal("0")


@dataclass(frozen=True)
class ReplayResult:
    trades: int
    total_pnl: Decimal
    win_rate: Decimal
    max_drawdown: Decimal


def replay(
    snapshots: list[dict[int, OrderBook]],
    *,
    quantity: Decimal = Decimal("10"),
    fee_bps: Decimal = Decimal("100"),
) -> ReplayResult:
    """Replay ordered book snapshots through the engine (causal, in order)."""
    engine = Engine(quantity=quantity, fee_bps=fee_bps)
    trades = 0
    pnl = ZERO
    wins = 0
    equity = ZERO
    peak = ZERO
    max_dd = ZERO
    for books in snapshots:
        result = engine.scan_once(books)
        for opp in result.opportunities:
            if not opp.verified:
                continue
            trades += 1
            pnl += opp.guaranteed_profit
            equity += opp.guaranteed_profit
            peak = max(peak, equity)
            max_dd = max(max_dd, peak - equity)
            if opp.guaranteed_profit > ZERO:
                wins += 1
    win_rate = (Decimal(wins) / Decimal(trades)) if trades else ZERO
    return ReplayResult(trades=trades, total_pnl=pnl, win_rate=win_rate, max_drawdown=max_dd)
