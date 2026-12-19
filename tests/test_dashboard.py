"""Dashboard data + adapter sanitizer tests."""

from northline.adapters.predict_fun import PredictFunReadOnlyAdapter, sanitize_api_key
from northline.dashboard_data import STRATEGY_OPTIONS, run_dashboard_simulation


def test_sanitize_api_key():
    assert sanitize_api_key(None) == ""
    assert sanitize_api_key("  abc  ") == "abc"
    assert sanitize_api_key("Bearer xyz") == "xyz"


def test_adapter_rejects_non_predict_fun_hosts():
    import pytest

    with pytest.raises(ValueError):
        PredictFunReadOnlyAdapter(rest_base_url="https://example.com")


def test_adapter_uses_cursor_fields_for_market_pages(monkeypatch):
    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    calls = []
    responses = iter([
        {"success": True, "cursor": "next", "data": [{"id": 1}]},
        {"success": True, "cursor": None, "data": [{"id": 2}]},
    ])
    def fake_get(url, params=None):
        calls.append(params)
        return next(responses)
    monkeypatch.setattr(adapter, "_get", fake_get)
    rows1, cursor = adapter._list_market_page(100)
    rows2, next_cursor = adapter._list_market_page(100, cursor)
    assert [row["id"] for row in rows1 + rows2] == [1, 2]
    assert next_cursor is None
    assert calls == [
        {"first": 100, "status": "OPEN"},
        {"first": 100, "after": "next", "status": "OPEN"},
    ]
    adapter.close()


def test_testnet_adapter_omits_any_configured_api_key(monkeypatch):
    adapter = PredictFunReadOnlyAdapter(
        rest_base_url="https://api-testnet.predict.fun",
        api_key="should-not-be-sent",
        max_requests_per_minute=120,
    )
    calls = []
    class Response:
        status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            return {"success": True, "data": []}
    def fake_get(url, **kwargs):
        calls.append(kwargs)
        return Response()
    monkeypatch.setattr(adapter._session, "get", fake_get)
    monkeypatch.setattr(adapter, "_throttle", lambda: None)
    adapter.list_markets(limit=1)
    assert "x-api-key" not in calls[0]["headers"]
    adapter.close()


def test_adapter_paginates_and_caches_market_directory(monkeypatch):
    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    pages = {
        None: ([{"id": 1}, {"id": 2}], "cursor-1"),
        "cursor-1": ([{"id": 3}], None),
    }
    calls = []
    def fake_page(limit, cursor=None, status="OPEN"):
        calls.append((limit, cursor, status))
        return pages[cursor]
    monkeypatch.setattr(adapter, "_list_market_page", fake_page)
    first = adapter.list_all_markets(max_markets=10, page_size=2)
    second = adapter.list_all_markets(max_markets=10, page_size=2)
    assert [m["id"] for m in first] == [1, 2, 3]
    assert second == first
    assert calls == [(2, None, "OPEN"), (2, "cursor-1", "OPEN")]
    adapter.close()


def test_adapter_uses_documented_batched_orderbook_endpoint(monkeypatch):
    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    calls = []
    def fake_get(url, params=None):
        calls.append((url, params))
        return {"data": [
            {"marketId": 11, "bids": [[0.4, 10]], "asks": [[0.5, 10]]},
            {"marketId": 12, "bids": [], "asks": []},
        ]}
    monkeypatch.setattr(adapter, "_get", fake_get)
    books = adapter.get_orderbooks([11, 12])
    assert calls == [("https://api.predict.fun/v1/markets/orderbooks", {"ids": "11,12"})]
    assert set(books) == {11, 12}
    assert books[11]["data"]["marketId"] == 11
    adapter.close()


def test_adapter_retries_rate_limit_without_following_redirects(monkeypatch):
    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120, retry_attempts=1)
    responses = []
    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.headers = {"Retry-After": "0"}
            self.payload = payload
            self.closed = False
        def close(self):
            self.closed = True
        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError("unexpected")
        def json(self):
            return self.payload
    responses.extend([Response(429, {}), Response(200, {"success": True, "data": []})])
    calls = []
    def fake_get(url, **kwargs):
        calls.append(kwargs)
        return responses.pop(0)
    monkeypatch.setattr(adapter._session, "get", fake_get)
    monkeypatch.setattr(adapter, "_throttle", lambda: None)
    monkeypatch.setattr(adapter, "_retry_delay", lambda response, attempt: 0)
    assert adapter._get("https://api.predict.fun/v1/markets") == {"success": True, "data": []}
    assert adapter.retry_count == 1
    assert len(calls) == 2
    assert all(call["allow_redirects"] is False for call in calls)
    adapter.close()


def test_adapter_rejects_batch_larger_than_documented_limit():
    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    import pytest
    with pytest.raises(ValueError, match="at most 100"):
        adapter.get_orderbooks(list(range(1, 102)))
    adapter.close()


def test_adapter_normalizes_common_market_response_shapes(monkeypatch):
    adapter = PredictFunReadOnlyAdapter()
    monkeypatch.setattr(adapter, "_get", lambda *args, **kwargs: {"data": {"items": [{"id": 7}]}})
    assert adapter.list_markets() == [{"id": 7}]


def test_documented_read_endpoints_and_auth_header(monkeypatch):
    import northline.adapters.predict_fun as module

    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": {"bids": [], "asks": []}}

    def fake_get(url, *, headers, params, timeout, allow_redirects):
        calls.append((url, headers, params, timeout))
        return Response()

    adapter = PredictFunReadOnlyAdapter(api_key="mock-key", max_requests_per_minute=120)
    monkeypatch.setattr(adapter._session, "get", fake_get)
    monkeypatch.setattr(adapter, "_throttle", lambda: None)
    adapter.list_markets(limit=7)
    adapter.get_orderbook(314)
    assert calls[0][0] == "https://api.predict.fun/v1/markets"
    assert calls[0][1]["x-api-key"] == "mock-key"
    assert calls[0][2] == {"first": 7, "status": "OPEN"}
    assert calls[1][0] == "https://api.predict.fun/v1/markets/314/orderbook"
    assert calls[1][1]["x-api-key"] == "mock-key"


def test_strategy_options():
    assert STRATEGY_OPTIONS == ["A", "B", "C", "D", "E"]


def test_live_without_key_returns_error_snapshot(monkeypatch):
    monkeypatch.delenv("PREDICT_FUN_API_KEY", raising=False)
    snap = run_dashboard_simulation(sim_mode="Live Read-Only", api_key="", rest_base_url="https://api.predict.fun")
    assert "error" in snap["summary"]
    assert snap["markets"] == []


def test_live_mode_reads_api_key_from_environment(monkeypatch):
    import northline.adapters.predict_fun as adapter_module

    class EmptyAdapter:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "mock-env-key"

        def list_markets(self, limit=100):
            return []

        def get_orderbook(self, market_id):
            raise AssertionError("No market should require an orderbook")

    monkeypatch.setenv("PREDICT_FUN_API_KEY", "mock-env-key")
    monkeypatch.setattr(adapter_module, "PredictFunReadOnlyAdapter", EmptyAdapter)
    snap = run_dashboard_simulation(sim_mode="Live Read-Only", api_key="", rest_base_url="https://api.predict.fun")
    assert "error" not in snap["summary"]
    assert snap["summary"]["search"]["markets_listed"] == 0


def test_deterministic_snapshot_shape():
    snap = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    for key in ("summary", "markets", "opportunities", "trades", "books", "alerts", "risk"):
        assert key in snap


def test_realistic_faults_report_crossed_and_stale_books():
    snap = run_dashboard_simulation(sim_mode="Realistic faults", seed=42)
    kinds = {alert["kind"] for alert in snap["alerts"]}
    assert "crossed" in kinds
    assert "stale" in kinds
    assert not any(opp["market_ids"][0] in (1, 2) for opp in snap["opportunities"])
