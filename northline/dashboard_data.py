"""Dashboard data layer: builds the snapshot dict consumed by app_pages.

Snapshot shape:
  {
    "summary": {fetched_at_utc, feed_version, ws_connected, ws_status,
                ws_ticks, verified_relationships, paper_trades_executed, error?},
    "markets": [...], "opportunities": [...], "trades": [...],
    "books": {market_id: {...}}, "alerts": [...]
  }
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import os
import time
from typing import Any
from urllib.parse import urlparse

from northline.canonical import CanonicalMarket
from northline.config import Settings, load_settings
from northline.engine import Engine
from northline.orderbook import OrderBook, PriceLevel, derive_no_book
from northline.risk import RiskManager
from northline.simulator import simulate_opportunity

STRATEGY_OPTIONS: list[str] = ["A", "B", "C", "D", "E"]

ZERO = Decimal("0")


def _synthetic_books(seed: int = 42) -> tuple[dict[int, OrderBook], dict[int, CanonicalMarket]]:
    """Deterministic synthetic BNB markets for replay/offline mode."""
    import random

    rng = random.Random(seed)
    books: dict[int, OrderBook] = {}
    markets: dict[int, CanonicalMarket] = {}
    # Three identical-settlement markets with valid books but deliberately
    # different quotes. Cross-market YES buy/sell is the only true arb here.
    specs = [
        (1, Decimal("0.390"), Decimal("0.400")),
        (2, Decimal("0.590"), Decimal("0.600")),
        (3, Decimal("0.300"), Decimal("0.310")),
    ]
    for mid, yes_bid, yes_ask in specs:
        # Small deterministic jitter so books differ per seed.
        jitter = Decimal(str(rng.uniform(-0.005, 0.005))).quantize(Decimal("0.001"))
        ask = (yes_ask + jitter).quantize(Decimal("0.001"))
        bid = (yes_bid + jitter).quantize(Decimal("0.001"))
        books[mid] = OrderBook(
            market_id=mid,
            bids=(PriceLevel(bid, Decimal("500")), PriceLevel(bid - Decimal("0.002"), Decimal("300"))),
            asks=(PriceLevel(ask, Decimal("500")), PriceLevel(ask + Decimal("0.002"), Decimal("300"))),
            timestamp_ms=int(time.time() * 1000),
            decimal_precision=3,
        )
        markets[mid] = CanonicalMarket(
            market_id=mid,
            title=f"BNB Up or Down (synthetic {mid})",
            underlying="BNB",
            resolution_source="bnb-oracle",
            tie_break_rule="none",
            void_policy="void",
            observation_mode="spot",
            window_start="2026-01-01T00:00:00Z",
            window_end="2026-01-01T01:00:00Z",
            threshold=Decimal("600"),
            decimal_precision=3,
            category_slug="crypto",
            fee_rate_bps=Decimal("100"),
        )
    return books, markets


def _book_to_dict(book: OrderBook) -> dict[str, Any]:
    no_book = derive_no_book(book)
    return {
        "market_id": book.market_id,
        "timestamp_ms": book.timestamp_ms,
        "received_at_ms": book.received_at_ms,
        "yes_bids": [[str(lv.price), str(lv.shares)] for lv in book.bids],
        "yes_asks": [[str(lv.price), str(lv.shares)] for lv in book.asks],
        "no_bids": [[str(lv.price), str(lv.shares)] for lv in no_book.bids],
        "no_asks": [[str(lv.price), str(lv.shares)] for lv in no_book.asks],
        "mid": str(book.mid) if book.mid is not None else None,
        "spread_bps": str(book.spread_bps) if book.spread_bps is not None else None,
    }


def run_dashboard_simulation(
    sim_mode: str = "Deterministic",
    seed: int = 42,
    api_key: str = "",
    rest_base_url: str = "https://api.predict.fun",
    paper_capital_usd: float | Decimal = 300,
    search_offset: int = 0,
    live_adapter: Any | None = None,
) -> dict[str, Any]:
    """Run one simulation cycle and return a dashboard snapshot dict."""
    settings = load_settings()
    bankroll = Decimal(str(paper_capital_usd))
    now = datetime.now(timezone.utc).isoformat()

    if sim_mode in {"Live Read-Only", "Live Dry Run"}:
        return _live_snapshot(
            api_key, rest_base_url, bankroll, settings, now, search_offset,
            live_adapter, dry_run=(sim_mode == "Live Dry Run"), seed=seed,
        )

    books, markets = _synthetic_books(seed=seed)
    if sim_mode == "Realistic faults":
        # Inject a crossed book + stale timestamp to exercise integrity alerts.
        books[2] = OrderBook(
            market_id=2,
            bids=(PriceLevel(Decimal("0.60"), Decimal("100")),),
            asks=(PriceLevel(Decimal("0.55"), Decimal("100")),),
            timestamp_ms=0,
            decimal_precision=3,
        )
        books[1] = replace(books[1], timestamp_ms=0)

    engine = Engine(
        min_edge_bps=Decimal(settings.min_net_edge_bps),
        max_staleness_ms=settings.max_staleness_ms,
        min_guaranteed_profit=settings.min_guaranteed_profit_usd,
        slippage_buffer_bps=Decimal(settings.slippage_buffer_bps),
        safety_buffer=settings.safety_buffer_usd,
    )
    result = engine.scan_once(books, markets)
    risk = RiskManager(
        total_capital=bankroll,
        max_per_opportunity=settings.max_capital_per_opportunity_usd,
        max_per_market=settings.max_capital_per_market_usd,
        max_concurrent_exposure=settings.max_concurrent_exposure_usd,
        max_unhedged_exposure=settings.max_unhedged_exposure_usd,
        daily_loss_limit=settings.daily_loss_limit_usd,
        max_drawdown_pct=settings.max_drawdown_pct,
    )
    trades: list[dict[str, Any]] = []
    for opp in result.opportunities:
        if not opp.verified:
            continue
        ok, _reason = risk.check(opp.gross_cost, opp.market_ids)
        if not ok:
            continue
        fill = simulate_opportunity(opp, seed=seed)
        if fill.quantity <= ZERO:
            continue
        risk.record_fill(fill.gross_cost, opp.market_ids, fill.pnl)
        trades.append(
            {
                "market_id": fill.market_id,
                "market_ids": list(opp.market_ids),
                "strategy": opp.strategy,
                "quantity": str(fill.quantity),
                "gross_cost": str(fill.gross_cost),
                "guaranteed_profit": str(fill.guaranteed_profit),
                "pnl": str(fill.pnl),
                "verified": fill.verified,
            }
        )

    verified_count = sum(1 for o in result.opportunities if o.verified)
    return {
        "summary": {
            "fetched_at_utc": now,
            "feed_version": 1,
            "ws_connected": False,
            "ws_status": "Replay",
            "ws_ticks": 0,
            "verified_relationships": verified_count,
            "paper_trades_executed": len(trades),
            "min_net_edge_bps": settings.min_net_edge_bps,
            "min_guaranteed_profit_usd": str(settings.min_guaranteed_profit_usd),
            "mode": sim_mode,
        },
        "markets": [
            {"market_id": m.market_id, "title": m.title, "underlying": m.underlying, "category_slug": m.category_slug}
            for m in markets.values()
        ],
        "opportunities": [o.as_dict() for o in result.opportunities],
        "trades": trades,
        "books": {str(mid): _book_to_dict(b) for mid, b in books.items()},
        "alerts": [{"market_id": a.market_id, "kind": a.kind, "detail": a.detail} for a in result.alerts],
        "risk": {"exposure": str(risk.exposure), "kill_switch": risk.kill_switch},
    }


def _make_live_dry_run_trades(
    opportunities: list[Any],
    *,
    bankroll: Decimal,
    settings: Settings,
    seed: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], RiskManager]:
    """Paper-simulate verified live-book candidates; never contacts write APIs."""
    risk = RiskManager(
        total_capital=bankroll,
        max_per_opportunity=settings.max_capital_per_opportunity_usd,
        max_per_market=settings.max_capital_per_market_usd,
        max_concurrent_exposure=settings.max_concurrent_exposure_usd,
        max_unhedged_exposure=settings.max_unhedged_exposure_usd,
        daily_loss_limit=settings.daily_loss_limit_usd,
        max_drawdown_pct=settings.max_drawdown_pct,
    )
    trades: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []
    for index, opportunity in enumerate(opportunities):
        if not opportunity.verified or opportunity.settlement_confidence != Decimal("1.0"):
            continue
        allowed, reason = risk.check(opportunity.gross_cost, opportunity.market_ids)
        if not allowed:
            alerts.append({
                "market_id": opportunity.market_ids[0] if opportunity.market_ids else 0,
                "kind": "dry_run_risk_rejected",
                "detail": reason,
            })
            continue
        digest = hashlib.sha256(opportunity.opportunity_id.encode("utf-8")).digest()
        opportunity_seed = seed + int.from_bytes(digest[:4], "big") + index
        try:
            fill = simulate_opportunity(opportunity, seed=opportunity_seed)
        except Exception as exc:
            alerts.append({
                "market_id": opportunity.market_ids[0] if opportunity.market_ids else 0,
                "kind": "dry_run_simulation_error",
                "detail": str(exc),
            })
            continue
        if fill.quantity <= ZERO or fill.gross_cost <= ZERO:
            alerts.append({
                "market_id": fill.market_id,
                "kind": "dry_run_no_fill",
                "detail": "Seeded paper simulation produced no fill; no order was sent",
            })
            continue
        risk.record_fill(fill.gross_cost, opportunity.market_ids, fill.pnl)
        trades.append({
            "market_id": fill.market_id,
            "market_ids": list(opportunity.market_ids),
            "strategy": opportunity.strategy,
            "quantity": str(fill.quantity),
            "gross_cost": str(fill.gross_cost),
            "guaranteed_profit": str(fill.guaranteed_profit),
            "pnl": str(fill.pnl),
            "verified": fill.verified,
            "dry_run": True,
            "execution_mode": "PAPER SIMULATION ONLY — no order sent",
        })
    return trades, alerts, risk


def _live_snapshot(
    api_key: str,
    rest_base_url: str,
    bankroll: Decimal,
    settings: Settings,
    now: str,
    search_offset: int = 0,
    live_adapter: Any | None = None,
    *,
    dry_run: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    from northline.adapters.predict_fun import PredictFunReadOnlyAdapter
    from northline.search import search_opportunities

    api_key = api_key or os.environ.get(settings.api_key_env, "")
    testnet_no_key = urlparse(rest_base_url).hostname == "api-testnet.predict.fun"
    if not api_key and not testnet_no_key:
        return {
            "summary": {
                "error": "Mainnet Live Read-Only requires PREDICT_FUN_API_KEY; Predict.fun documents Testnet REST reads as keyless.",
                "fetched_at_utc": now,
                "feed_version": 0,
                "ws_connected": False,
                "ws_status": "No key",
                "ws_ticks": 0,
                "verified_relationships": 0,
                "paper_trades_executed": 0,
                "mode": "Live Dry Run" if dry_run else "Live Read-Only",
            },
            "markets": [],
            "opportunities": [],
            "trades": [],
            "books": {},
            "alerts": [],
            "risk": {"exposure": "0", "kill_switch": False},
        }
    try:
        adapter = live_adapter or PredictFunReadOnlyAdapter(
            rest_base_url=rest_base_url,
            api_key=api_key,
            max_requests_per_minute=settings.max_requests_per_minute,
            timeout_s=settings.request_timeout_s,
        )
        engine = Engine(
            min_edge_bps=Decimal(settings.min_net_edge_bps),
            max_staleness_ms=settings.max_staleness_ms,
            min_guaranteed_profit=settings.min_guaranteed_profit_usd,
            slippage_buffer_bps=Decimal(settings.slippage_buffer_bps),
            safety_buffer=settings.safety_buffer_usd,
        )
        search = search_opportunities(
            adapter,
            engine=engine,
            market_limit=1000,
            page_size=100,
            markets_per_cycle=100,
            scan_offset=search_offset,
            allowed_assets=settings.assets,
        )
        markets = list(search.markets)
        books = search.books
        if dry_run:
            trades, dry_run_alerts, risk = _make_live_dry_run_trades(
                list(search.opportunities), bankroll=bankroll, settings=settings, seed=seed
            )
        else:
            trades, dry_run_alerts = [], []
            risk = RiskManager(
                total_capital=bankroll,
                max_per_opportunity=settings.max_capital_per_opportunity_usd,
                max_per_market=settings.max_capital_per_market_usd,
                max_concurrent_exposure=settings.max_concurrent_exposure_usd,
                max_unhedged_exposure=settings.max_unhedged_exposure_usd,
                daily_loss_limit=settings.daily_loss_limit_usd,
                max_drawdown_pct=settings.max_drawdown_pct,
            )
        verified_count = sum(1 for o in search.opportunities if o.verified)
        return {
            "summary": {
                "fetched_at_utc": now,
                "feed_version": 1,
                "ws_connected": False,
                "ws_status": "REST polling · dry run" if dry_run else "REST polling",
                "ws_ticks": len(books),
                "verified_relationships": verified_count,
                "paper_trades_executed": len(trades),
                "min_net_edge_bps": settings.min_net_edge_bps,
                "min_guaranteed_profit_usd": str(settings.min_guaranteed_profit_usd),
                "mode": "Live Dry Run" if dry_run else "Live Read-Only",
                "dry_run": dry_run,
                "search": search.diagnostics(),
            },
            "markets": [
                {"market_id": m.market_id, "title": m.title, "underlying": m.underlying, "category_slug": m.category_slug}
                for m in markets
            ],
            "opportunities": [o.as_dict() for o in search.opportunities],
            "trades": trades,
            "books": {str(mid): _book_to_dict(b) for mid, b in books.items()},
            "alerts": [
                *(a if isinstance(a, dict) else {"market_id": a.market_id, "kind": a.kind, "detail": a.detail}
                  for a in search.alerts),
                *dry_run_alerts,
            ],
            "risk": {"exposure": str(risk.exposure), "kill_switch": risk.kill_switch},
        }
    except Exception as exc:
        return {
            "summary": {
                "error": f"Live feed failed: {exc}",
                "fetched_at_utc": now,
                "feed_version": 0,
                "ws_connected": False,
                "ws_status": "Error",
                "ws_ticks": 0,
                "verified_relationships": 0,
                "paper_trades_executed": 0,
                "mode": "Live Dry Run" if dry_run else "Live Read-Only",
            },
            "markets": [],
            "opportunities": [],
            "trades": [],
            "books": {},
            "alerts": [],
            "risk": {"exposure": "0", "kill_switch": True},
        }
