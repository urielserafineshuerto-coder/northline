"""Northline 2.0 CLI for simulation and ledger operations (no live execution)."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal

from northline.config import load_settings
from northline.dashboard_data import run_dashboard_simulation
from northline.ledger import Ledger, verify_dict


def _cmd_run_sim(args: argparse.Namespace) -> int:
    snapshot = run_dashboard_simulation(
        sim_mode="Deterministic",
        seed=42,
        paper_capital_usd=load_settings().total_paper_capital_usd,
    )
    summary = snapshot.get("summary", {})
    print(json.dumps(summary, indent=2, default=str))
    print(f"Opportunities: {len(snapshot.get('opportunities', []))}")
    print(f"Paper trades: {len(snapshot.get('trades', []))}")
    return 0


def _cmd_init_ledger(args: argparse.Namespace) -> int:
    settings = load_settings()
    ledger = Ledger(settings.ledger_db_path)
    ledger.append("init", {"paper_only": True, "assets": list(settings.assets)})
    ledger.close()
    print(f"Ledger initialized at {settings.ledger_db_path}")
    return 0


def _cmd_verify_ledger(args: argparse.Namespace) -> int:
    settings = load_settings()
    ledger = Ledger(settings.ledger_db_path)
    result = ledger.verify()
    ledger.close()
    print(json.dumps(verify_dict(result), indent=2))
    return 0 if result.ok else 1


def _cmd_reset_ledger(args: argparse.Namespace) -> int:
    settings = load_settings()
    ledger = Ledger(settings.ledger_db_path)
    ledger.reset()
    ledger.close()
    print(f"Ledger reset at {settings.ledger_db_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="northline", description="Northline 2.0 Predict.fun scanner and paper simulator")
    sub = parser.add_subparsers(dest="command", required=True)
    p_sim = sub.add_parser("run-sim", help="Run offline BNB scenario suite")
    p_sim.add_argument("--in-memory", action="store_true", help="Run without touching disk")
    p_sim.set_defaults(func=_cmd_run_sim)
    p_init = sub.add_parser("init-ledger", help="Initialize the audit ledger")
    p_init.set_defaults(func=_cmd_init_ledger)
    p_verify = sub.add_parser("verify-ledger", help="Verify the audit ledger chain")
    p_verify.set_defaults(func=_cmd_verify_ledger)
    p_reset = sub.add_parser("reset-ledger", help="Reset the audit ledger")
    p_reset.set_defaults(func=_cmd_reset_ledger)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
