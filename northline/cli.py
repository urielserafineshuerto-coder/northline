"""Northline Market Hunter CLI: offline demo and read-only market scanning."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sys
import time
from math import isfinite
from typing import Any

from northline.adapters.predict_fun import (
    PredictFunReadOnlyAdapter,
    is_testnet_api_url,
    sanitize_api_key,
)
from northline.config import Settings, load_settings
from northline.dashboard_data import run_dashboard_simulation
from northline.engine import Engine
from northline.search import scan_market_quality


def _alert_as_dict(alert: Any) -> dict[str, Any]:
    """Keep diagnostic alerts structured in CLI JSONL output."""
    if isinstance(alert, dict):
        return alert
    return {
        "market_id": getattr(alert, "market_id", None),
        "kind": getattr(alert, "kind", "scanner_alert"),
        "detail": getattr(alert, "detail", str(alert)),
    }


def _engine_from_settings(settings: Settings) -> Engine:
    """Build the quality scanner from configured score weights/thresholds."""
    return Engine(
        max_staleness_ms=settings.max_staleness_ms,
        depth_levels=settings.depth_levels,
        target_depth_usd=settings.target_depth_usd,
        target_spread=settings.target_spread,
        max_spread=settings.max_spread,
        min_balanced_depth_usd=settings.min_balanced_depth_usd,
    )


def _cmd_hunt_markets(args: argparse.Namespace) -> int:
    """Run read-only market-quality scans; never submits orders."""
    if args.cycles < 1:
        print("--cycles must be at least 1 (use --watch for continuous scanning)", file=sys.stderr)
        return 2
    if not isfinite(args.interval) or args.interval < 5.0:
        print("--interval must be finite and at least 5 seconds", file=sys.stderr)
        return 2
    if args.market_limit is not None and not 1 <= args.market_limit <= 10_000:
        print("--market-limit must be between 1 and 10000", file=sys.stderr)
        return 2
    if args.markets_per_cycle is not None and not 1 <= args.markets_per_cycle <= 10_000:
        print("--markets-per-cycle must be between 1 and 10000", file=sys.stderr)
        return 2

    settings = load_settings(args.config)
    market_limit = settings.market_limit if args.market_limit is None else args.market_limit
    markets_per_cycle = (
        (settings.markets_per_cycle if args.market_limit is None else market_limit)
        if args.markets_per_cycle is None
        else args.markets_per_cycle
    )
    if markets_per_cycle > market_limit:
        print("--markets-per-cycle cannot exceed --market-limit", file=sys.stderr)
        return 2
    api_key = sanitize_api_key(os.environ.get(settings.api_key_env, ""))
    if not is_testnet_api_url(settings.rest_base_url) and not api_key:
        print(
            f"Mainnet read-only scan requires {settings.api_key_env} in the environment; "
            "no request was made.",
            file=sys.stderr,
        )
        return 2

    adapter = PredictFunReadOnlyAdapter(
        rest_base_url=settings.rest_base_url,
        api_key=api_key,
        markets_path=settings.markets_path,
        orderbook_path_template=settings.orderbook_path_template,
        timeout_s=settings.request_timeout_s,
        max_requests_per_minute=settings.max_requests_per_minute,
    )
    engine = _engine_from_settings(settings)
    cycle = 0
    scan_offset = 0
    try:
        while args.watch or cycle < args.cycles:
            started = time.monotonic()
            cycle += 1
            try:
                result = scan_market_quality(
                    adapter,
                    engine=engine,
                    market_limit=market_limit,
                    page_size=settings.page_size,
                    markets_per_cycle=markets_per_cycle,
                    scan_offset=scan_offset,
                    allowed_assets=settings.assets,
                )
                scan_offset = result.next_scan_offset
                record: dict[str, Any] = {
                    "mode": "market_quality_read_only",
                    "cycle": cycle,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "read_only": True,
                    "orders_submitted": 0,
                    "diagnostics": result.diagnostics(),
                    "signals": [item.as_dict() for item in result.signals],
                    "alerts": [_alert_as_dict(alert) for alert in result.alerts],
                    "requests_total": adapter.request_count,
                    "retries_total": adapter.retry_count,
                }
            except Exception as exc:
                # Emit structured failures without exposing credentials. The adapter
                # never places orders; watch mode waits before trying again.
                record = {
                    "mode": "market_quality_read_only",
                    "cycle": cycle,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "read_only": True,
                    "orders_submitted": 0,
                    "error": f"{type(exc).__name__}: {exc}",
                    "requests_total": adapter.request_count,
                    "retries_total": adapter.retry_count,
                }
                print(json.dumps(record, default=str), flush=True)
                if not args.watch:
                    return 1
            else:
                print(json.dumps(record, default=str), flush=True)

            if args.watch or cycle < args.cycles:
                remaining = args.interval - (time.monotonic() - started)
                if remaining > 0:
                    time.sleep(remaining)
    except KeyboardInterrupt:
        print("Read-only scanner stopped by operator.", file=sys.stderr)
    finally:
        adapter.close()
    return 0


def _cmd_run_sim(args: argparse.Namespace) -> int:
    snapshot = run_dashboard_simulation(
        sim_mode="Deterministic",
        seed=42,
    )
    summary = snapshot.get("summary", {})
    print(json.dumps(summary, indent=2, default=str))
    print(f"Markets scored: {len(snapshot.get('signals', []))}")
    print("Directional recommendations: 0")
    return 0



def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="northline", description="Northline read-only Predict.fun market-quality hunter")
    sub = parser.add_subparsers(dest="command", required=True)
    p_sim = sub.add_parser("run-sim", help="Run deterministic market-quality hunter demo")
    p_sim.add_argument("--in-memory", action="store_true", help="Run without touching disk")
    p_sim.set_defaults(func=_cmd_run_sim)
    p_hunt = sub.add_parser(
        "hunt",
        help="Rank live Predict.fun markets by spread, visible depth, and freshness; read-only",
    )
    p_hunt.add_argument("--config", help="TOML config path (defaults to config.default.toml)")
    p_hunt.add_argument("--watch", action="store_true", help="Continue scanning until Ctrl-C")
    p_hunt.add_argument("--cycles", type=int, default=1, help="Number of scans when not watching (default: 1)")
    p_hunt.add_argument("--interval", type=float, default=15.0, help="Seconds between scans; minimum 5")
    p_hunt.add_argument("--market-limit", type=int, default=None, help="Maximum discovered market universe (config default: 10000)")
    p_hunt.add_argument(
        "--markets-per-cycle",
        type=int,
        default=None,
        help="Markets scanned each cycle (defaults to --market-limit for full-universe scans)",
    )
    p_hunt.set_defaults(func=_cmd_hunt_markets)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
