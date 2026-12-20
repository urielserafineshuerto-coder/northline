"""Benchmark smoke: engine scan over synthetic books completes fast."""

import time
from decimal import Decimal

from northline.dashboard_data import run_dashboard_simulation


def test_run_sim_completes():
    start = time.perf_counter()
    snapshot = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    elapsed = time.perf_counter() - start
    assert elapsed < 5.0
    assert "summary" in snapshot
    assert snapshot["summary"]["paper_trades_executed"] >= 0


def test_run_sim_deterministic():
    a = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    b = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    assert len(a["opportunities"]) == len(b["opportunities"])
    assert len(a["trades"]) == len(b["trades"])
