"""Per-session live heartbeat history tests."""

from northline.live_feed import LiveArbitrageFeed


def test_network_scan_does_not_hold_snapshot_state_lock(monkeypatch):
    import threading
    import northline.live_feed as module

    started = threading.Event()
    release = threading.Event()
    def slow_scan(**kwargs):
        started.set()
        assert release.wait(timeout=2)
        return {"summary": {}, "markets": [], "books": {}, "opportunities": []}
    monkeypatch.setattr(module, "run_dashboard_simulation", slow_scan)
    feed = LiveArbitrageFeed(ttl_s=0)
    failures = []
    thread = threading.Thread(target=lambda: _capture_failure(feed, failures))
    thread.start()
    assert started.wait(timeout=1)
    acquired = feed._lock.acquire(timeout=0.2)
    if acquired:
        feed._lock.release()
    release.set()
    thread.join(timeout=2)
    feed.close()
    assert acquired
    assert not thread.is_alive()
    assert failures == []


def _capture_failure(feed, failures):
    try:
        feed.get_latest_snapshot()
    except Exception as exc:
        failures.append(exc)


def test_live_feed_selects_live_dry_run_mode_without_write_client(monkeypatch):
    import northline.live_feed as module

    seen = {}
    def fake_run(**kwargs):
        seen.update(kwargs)
        return {"summary": {"mode": "Live Dry Run", "search": {"next_scan_offset": 0}},
                "markets": [], "books": {}, "opportunities": [], "trades": []}
    monkeypatch.setattr(module, "run_dashboard_simulation", fake_run)
    feed = LiveArbitrageFeed(ttl_s=0, dry_run=True)
    snapshot = feed.get_latest_snapshot()
    assert seen["sim_mode"] == "Live Dry Run"
    assert snapshot["summary"]["mode"] == "Live Dry Run"
    feed.close()


def test_live_feed_appends_midpoints_to_bounded_history(monkeypatch):
    import northline.live_feed as module

    snapshots = iter([
        {"summary": {"fetched_at_utc": "2026-01-01T00:00:00+00:00", "search": {"next_scan_offset": 1}},
         "markets": [{"market_id": 11, "underlying": "BNB", "category_slug": "crypto"}],
         "books": {"11": {"mid": "0.40"}}},
        {"summary": {"fetched_at_utc": "2026-01-01T00:00:15+00:00", "search": {"next_scan_offset": 2}},
         "markets": [{"market_id": 11, "underlying": "BNB", "category_slug": "crypto"}],
         "books": {"11": {"mid": "0.42"}}},
    ])
    offsets = []
    def fake_run(**kwargs):
        offsets.append(kwargs["search_offset"])
        return next(snapshots)
    monkeypatch.setattr(module, "run_dashboard_simulation", fake_run)
    feed = LiveArbitrageFeed(ttl_s=0)
    first = feed.get_latest_snapshot()
    second = feed.get_latest_snapshot()
    assert len(first["price_history"]) == 1
    assert [p["mid"] for p in second["price_history"]] == ["0.40", "0.42"]
    assert second["price_history"][-1]["timestamp_utc"] == "2026-01-01T00:00:15+00:00"
    assert second["price_history"][-1]["category_slug"] == "crypto"
    assert second["price_history"][-1]["underlying"] == "BNB"
    assert offsets == [0, 1]
    feed.close()
