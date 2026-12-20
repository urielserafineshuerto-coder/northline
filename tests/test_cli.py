"""Read-only scanner CLI safety and control tests."""

from __future__ import annotations

import json
from argparse import Namespace
from decimal import Decimal
from types import SimpleNamespace

import pytest

from northline import cli
from northline.config import Settings


def test_cli_engine_preserves_configured_quality_criteria():
    settings = Settings(
        target_spread=Decimal("0.10"),
        target_depth_usd=Decimal("100"),
        max_spread=Decimal("0.04"),
        min_balanced_depth_usd=Decimal("275"),
    )

    engine = cli._engine_from_settings(settings)

    assert engine.max_spread == Decimal("0.04")
    assert engine.min_balanced_depth_usd == Decimal("275")


def test_live_scan_cli_is_registered_with_safe_single_cycle_default():
    args = cli.build_parser().parse_args(["hunt"])

    assert args.command == "hunt"
    assert args.watch is False
    assert args.cycles == 1
    assert args.markets_per_cycle is None  # resolves to the full --market-limit by default
    assert args.market_limit is None  # uses config's full-universe cap
    assert args.func is cli._cmd_hunt_markets


def test_live_scan_rejects_too_fast_polling_before_loading_settings(capsys, monkeypatch):
    monkeypatch.setattr(cli, "load_settings", lambda *_: (_ for _ in ()).throw(AssertionError("should not load")))
    args = Namespace(cycles=1, interval=1, market_limit=1000, markets_per_cycle=100)

    assert cli._cmd_hunt_markets(args) == 2
    assert "at least 5 seconds" in capsys.readouterr().err


@pytest.mark.parametrize("interval", [float("nan"), float("inf"), float("-inf")])
def test_live_scan_rejects_nonfinite_polling_interval_before_loading_settings(
    interval, capsys, monkeypatch
):
    monkeypatch.setattr(cli, "load_settings", lambda *_: (_ for _ in ()).throw(AssertionError("should not load")))
    args = Namespace(cycles=1, interval=interval, market_limit=1000, markets_per_cycle=100, config=None)

    assert cli._cmd_hunt_markets(args) == 2
    assert "finite" in capsys.readouterr().err


def test_live_scan_rejects_cycle_larger_than_universe_before_creating_adapter(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "load_settings",
        lambda *_: Settings(rest_base_url="https://api-testnet.predict.fun"),
    )
    monkeypatch.setattr(
        cli,
        "PredictFunReadOnlyAdapter",
        lambda **_: (_ for _ in ()).throw(AssertionError("adapter must not be created")),
    )
    args = Namespace(
        cycles=1,
        interval=15,
        market_limit=2,
        markets_per_cycle=3,
        config=None,
        watch=False,
    )

    assert cli._cmd_hunt_markets(args) == 2
    assert "cannot exceed --market-limit" in capsys.readouterr().err


def test_mainnet_scan_rejects_bare_bearer_key_before_adapter_creation(monkeypatch, capsys):
    monkeypatch.setenv("PREDICT_FUN_API_KEY", "Bearer ")
    monkeypatch.setattr(cli, "load_settings", lambda *_: Settings())
    monkeypatch.setattr(
        cli,
        "PredictFunReadOnlyAdapter",
        lambda **_: (_ for _ in ()).throw(AssertionError("adapter should not be created")),
    )
    args = Namespace(cycles=1, interval=15, market_limit=1000, markets_per_cycle=100,
                     config=None, watch=False)

    assert cli._cmd_hunt_markets(args) == 2
    assert "no request was made" in capsys.readouterr().err


def test_mainnet_scan_without_key_makes_no_adapter_or_network_request(monkeypatch, capsys):
    monkeypatch.delenv("PREDICT_FUN_API_KEY", raising=False)
    monkeypatch.setattr(cli, "load_settings", lambda *_: Settings())
    monkeypatch.setattr(
        cli,
        "PredictFunReadOnlyAdapter",
        lambda **_: (_ for _ in ()).throw(AssertionError("adapter should not be created")),
    )
    args = Namespace(cycles=1, interval=15, market_limit=1000, markets_per_cycle=100, config=None, watch=False)

    assert cli._cmd_hunt_markets(args) == 2
    assert "no request was made" in capsys.readouterr().err


def test_live_scanner_rotates_and_emits_jsonl_without_order_submission(monkeypatch, capsys):
    testnet = Settings(rest_base_url="https://api-testnet.predict.fun")
    monkeypatch.setattr(cli, "load_settings", lambda *_: testnet)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)

    class FakeAdapter:
        request_count = 7
        retry_count = 1
        closed = False

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def close(self):
            self.closed = True

    adapter = FakeAdapter()
    monkeypatch.setattr(cli, "PredictFunReadOnlyAdapter", lambda **kwargs: adapter)
    calls = []

    def fake_search(adapter_arg, **kwargs):
        from northline.integrity import IntegrityAlert

        calls.append(kwargs)
        return SimpleNamespace(
            next_scan_offset=kwargs["scan_offset"] + 100,
            diagnostics=lambda: {"markets_scanned": 100},
            signals=(),
            alerts=(IntegrityAlert(42, "stale", "Snapshot is stale"),),
        )

    monkeypatch.setattr(cli, "scan_market_quality", fake_search)
    args = Namespace(
        cycles=2,
        interval=5,
        market_limit=1000,
        markets_per_cycle=None,
        config=None,
        watch=False,
    )

    assert cli._cmd_hunt_markets(args) == 0
    assert adapter.closed
    assert [call["scan_offset"] for call in calls] == [0, 100]
    assert all(call["markets_per_cycle"] == 1000 for call in calls)
    assert cli._engine_from_settings(testnet).max_staleness_ms == testnet.max_staleness_ms

    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(records) == 2
    assert all(record["mode"] == "market_quality_read_only" for record in records)
    assert all(record["read_only"] and record["orders_submitted"] == 0 for record in records)
    assert records[0]["requests_total"] == 7
    assert records[0]["alerts"] == [
        {"market_id": 42, "kind": "stale", "detail": "Snapshot is stale"}
    ]
