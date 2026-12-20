"""Benchmark smoke tests for the market-quality hunter."""

import time

from northline.dashboard_data import run_dashboard_simulation


def test_market_quality_demo_completes_quickly():
    start = time.perf_counter()
    snapshot = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    elapsed = time.perf_counter() - start

    assert elapsed < 5.0
    assert snapshot["summary"]["quality_signals"] > 0
    assert snapshot["summary"]["orders_submitted"] == 0
    assert all("profit_estimate" not in signal for signal in snapshot["signals"])


def test_market_quality_demo_is_seed_deterministic_except_freshness():
    first = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    second = run_dashboard_simulation(sim_mode="Deterministic", seed=42)

    assert [signal["market_id"] for signal in first["signals"]] == [
        signal["market_id"] for signal in second["signals"]
    ]
    assert [signal["quality_tier"] for signal in first["signals"]] == [
        signal["quality_tier"] for signal in second["signals"]
    ]
