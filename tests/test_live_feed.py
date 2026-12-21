"""Read-only market hunter feed cache, single-flight, and history tests."""

from __future__ import annotations

import threading
import time

import northline.live_feed as module
from northline.live_feed import MarketHunterFeed


class FakeAdapter:
    request_count = 3
    retry_count = 0
    last_latency_ms = 12.5

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False

    def close(self):
        self.closed = True


def install_fakes(monkeypatch, snapshot_factory):
    monkeypatch.setattr(module, "PredictFunReadOnlyAdapter", FakeAdapter)
    calls = []

    def run(**kwargs):
        calls.append(kwargs)
        return snapshot_factory()

    monkeypatch.setattr(module, "run_dashboard_simulation", run)
    return calls


def basic_snapshot():
    return {
        "summary": {"fetched_at_utc": "2026-12-20T00:00:00Z", "search": {}, "orders_submitted": 0},
        "markets": [],
        "signals": [],
        "books": {},
        "alerts": [],
    }


def test_live_feed_single_flights_concurrent_refreshes(monkeypatch):
    calls = install_fakes(monkeypatch, basic_snapshot)
    feed = MarketHunterFeed(ttl_s=60)
    results = []
    threads = [threading.Thread(target=lambda: results.append(feed.get_latest_snapshot())) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert len(calls) == 1
    assert len(results) == 2
    assert calls[0]["sim_mode"] == "Live Read-Only"
    assert all("paper_risk_manager" not in call for call in calls)
    assert results[0]["summary"]["orders_submitted"] == 0
    feed.close()


def test_live_feed_cache_expires_and_feed_closes_adapter(monkeypatch):
    calls = install_fakes(monkeypatch, basic_snapshot)
    feed = MarketHunterFeed(ttl_s=60)
    first = feed.get_latest_snapshot()
    second = feed.get_latest_snapshot()
    assert first is second
    assert len(calls) == 1

    feed.invalidate()
    feed.get_latest_snapshot()
    assert len(calls) == 2
    adapter = feed._adapter
    feed.close()
    assert adapter.closed


def test_live_feed_caches_market_quality_history_not_trade_history(monkeypatch):
    stamp = int(time.time() * 1000)
    snapshot = {
        "summary": {"fetched_at_utc": "2026-12-20T00:00:00Z", "search": {}},
        "markets": [{"market_id": 1, "underlying": "BNB", "category_slug": "crypto"}],
        "signals": [{"signal_id": "quality-1", "market_id": 1, "quality_score": "90", "quality_tier": "high_quality"}],
        "books": {
            "1": {
                "mid": "0.5",
                "best_bid": "0.49",
                "best_ask": "0.51",
                "timestamp_ms": stamp,
            }
        },
        "alerts": [],
    }
    calls = install_fakes(monkeypatch, lambda: snapshot.copy())
    feed = MarketHunterFeed(ttl_s=60)
    result = feed.get_latest_snapshot()

    assert result["signal_history"][0]["signal_id"] == "quality-1"
    assert result["price_history"][0]["underlying"] == "BNB"
    assert result["price_history"][0]["best_bid"] == "0.49"
    assert result["price_history"][0]["mid"] == "0.5"
    assert result["price_history"][0]["best_ask"] == "0.51"
    assert "opportunity_history" not in result
    assert "trades" not in result
    assert len(calls) == 1
    feed.close()


def test_live_feed_caps_price_history_market_count(monkeypatch):
    stamp = int(time.time() * 1000)
    markets = [
        {"market_id": market_id, "underlying": "BNB", "category_slug": "crypto"}
        for market_id in range(1, 102)
    ]
    snapshot = {
        "summary": {"fetched_at_utc": "2026-12-20T00:00:00Z", "search": {}},
        "markets": markets,
        "signals": [
            {"signal_id": f"quality-{market_id}", "market_id": market_id}
            for market_id in range(1, 102)
        ],
        "books": {
            str(market_id): {"mid": "0.5", "timestamp_ms": stamp}
            for market_id in range(1, 102)
        },
        "alerts": [],
    }
    install_fakes(monkeypatch, lambda: snapshot.copy())
    feed = MarketHunterFeed(ttl_s=60)

    result = feed.get_latest_snapshot()

    assert len(result["price_history"]) == 100
    assert {point["market_id"] for point in result["price_history"]} == {
        str(market_id) for market_id in range(2, 102)
    }
    feed.close()


def test_closed_feed_rejects_future_snapshot_requests(monkeypatch):
    install_fakes(monkeypatch, basic_snapshot)
    feed = MarketHunterFeed()
    feed.close()
    try:
        feed.get_latest_snapshot()
    except RuntimeError as exc:
        assert "closed" in str(exc)
    else:
        raise AssertionError("closed feed accepted a refresh")


def test_live_feed_advances_rotating_scan_offset(monkeypatch):
    def snapshot():
        data = basic_snapshot()
        data["summary"]["search"] = {"next_scan_offset": 40}
        return data

    calls = install_fakes(monkeypatch, snapshot)
    feed = MarketHunterFeed(ttl_s=0)
    feed.get_latest_snapshot()
    feed.get_latest_snapshot()
    assert calls[0]["search_offset"] == 0
    assert calls[1]["search_offset"] == 40
