"""Dashboard data + adapter sanitizer tests."""

import pytest

from northline.adapters.predict_fun import PredictFunReadOnlyAdapter, sanitize_api_key
from northline.dashboard_data import _book_to_dict, run_dashboard_simulation
from northline.orderbook import OrderBook, PriceLevel
from decimal import Decimal


def test_book_snapshot_includes_best_bid_ask_for_read_only_history():
    book = OrderBook(
        market_id=17,
        bids=(PriceLevel(Decimal("0.49"), Decimal("100")),),
        asks=(PriceLevel(Decimal("0.51"), Decimal("120")),),
        timestamp_ms=1_800_000_000_000,
    )

    snapshot = _book_to_dict(book)

    assert snapshot["best_bid"] == "0.49"
    assert snapshot["mid"] == "0.50"
    assert snapshot["best_ask"] == "0.51"


@pytest.mark.parametrize("api_key", ["   ", "\t\n", "Bearer", " Bearer   "])
def test_mainnet_dashboard_refuses_blank_or_bare_bearer_key_before_adapter_creation(
    api_key, monkeypatch
):
    import northline.adapters.predict_fun as adapter_module

    monkeypatch.delenv("PREDICT_FUN_API_KEY", raising=False)
    constructed = []

    class FakeAdapter:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

        def close(self):
            pass

    monkeypatch.setattr(adapter_module, "PredictFunReadOnlyAdapter", FakeAdapter)

    snapshot = run_dashboard_simulation(
        sim_mode="Live Read-Only",
        api_key=api_key,
        rest_base_url="https://api.predict.fun",
    )

    assert "no request was made" in snapshot["summary"]["error"]
    assert constructed == []


def test_mainnet_dashboard_sanitizes_environment_key_before_gate(monkeypatch):
    import northline.adapters.predict_fun as adapter_module

    monkeypatch.setenv("PREDICT_FUN_API_KEY", "Bearer   ")
    constructed = []

    class FakeAdapter:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

        def close(self):
            pass

    monkeypatch.setattr(adapter_module, "PredictFunReadOnlyAdapter", FakeAdapter)

    snapshot = run_dashboard_simulation(
        sim_mode="Live Read-Only",
        api_key="",
        rest_base_url="https://api.predict.fun",
    )

    assert "no request was made" in snapshot["summary"]["error"]
    assert constructed == []


def test_sanitize_api_key():
    assert sanitize_api_key(None) == ""
    assert sanitize_api_key("  abc  ") == "abc"
    assert sanitize_api_key("Bearer xyz") == "xyz"


@pytest.mark.parametrize("blank_key", ["", "   ", "Bearer", "Bearer   ", " bearer  "])
def test_sanitize_api_key_rejects_blank_bearer_prefix(blank_key):
    assert sanitize_api_key(blank_key) == ""


def test_adapter_rejects_non_predict_fun_hosts():
    import pytest

    with pytest.raises(ValueError):
        PredictFunReadOnlyAdapter(rest_base_url="https://example.com")


def test_adapter_uses_predict_rate_limit_reset_for_429_retry():
    from northline.adapters.predict_fun import PredictFunReadOnlyAdapter

    class Response:
        headers = {"RateLimit-Reset": "17"}

    assert PredictFunReadOnlyAdapter._retry_delay(Response(), 0) == 17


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


def test_testnet_adapters_omit_any_configured_api_key(monkeypatch):
    for host in ("api-testnet.predict.fun", "testnet-api.predict.fun"):
        adapter = PredictFunReadOnlyAdapter(
            rest_base_url=f"https://{host}",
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


def test_worker_requests_use_dedicated_sessions(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import northline.adapters.predict_fun as adapter_module

    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    main_thread_calls = []
    monkeypatch.setattr(
        adapter._session, "get", lambda *args, **kwargs: main_thread_calls.append(args) or _fake_response()
    )
    worker_sessions = []

    class WorkerSession:
        def mount(self, *args, **kwargs):
            pass
        def get(self, *args, **kwargs):
            return _fake_response()
        def close(self):
            pass

    monkeypatch.setattr(adapter_module.requests, "Session", lambda: worker_sessions.append(WorkerSession()) or worker_sessions[-1])
    monkeypatch.setattr(adapter, "_throttle", lambda: None)
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(adapter._get, "https://api.predict.fun/v1/markets").result()

    assert result["success"] is True
    assert main_thread_calls == []
    assert len(worker_sessions) == 1
    adapter.close()


def _fake_response():
    class Response:
        status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            return {"success": True, "data": []}
    return Response()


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


def test_adapter_rejects_repeated_market_cursor(monkeypatch):
    import pytest

    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    pages = iter([
        ([{"id": 1}], "repeat"),
        ([{"id": 2}], "repeat"),
    ])
    calls = []

    def fake_page(limit, cursor=None, status="OPEN"):
        calls.append((limit, cursor, status))
        return next(pages)

    monkeypatch.setattr(adapter, "_list_market_page", fake_page)

    with pytest.raises(RuntimeError, match="repeated cursor"):
        adapter.list_all_markets(max_markets=10, page_size=1)

    assert calls == [(1, None, "OPEN"), (1, "repeat", "OPEN")]
    adapter.close()


def test_adapter_rejects_duplicate_only_page_with_next_cursor(monkeypatch):
    import pytest

    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    pages = iter([
        ([{"id": 1}], "next"),
        ([{"id": 1}], "later"),
    ])
    calls = []

    def fake_page(limit, cursor=None, status="OPEN"):
        calls.append((limit, cursor, status))
        return next(pages)

    monkeypatch.setattr(adapter, "_list_market_page", fake_page)

    with pytest.raises(RuntimeError, match="no new market IDs"):
        adapter.list_all_markets(max_markets=10, page_size=1)

    assert calls == [(1, None, "OPEN"), (1, "next", "OPEN")]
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


def test_market_directory_enforces_its_hard_scan_limit(monkeypatch):
    import pytest

    adapter = PredictFunReadOnlyAdapter(max_requests_per_minute=120)
    monkeypatch.setattr(
        adapter,
        "_list_market_page",
        lambda *_args, **_kwargs: pytest.fail("oversized scan reached the network boundary"),
    )

    with pytest.raises(ValueError, match="10000"):
        adapter.list_all_markets(max_markets=10_001)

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


def test_live_without_key_returns_error_snapshot_without_requests(monkeypatch):
    monkeypatch.delenv("PREDICT_FUN_API_KEY", raising=False)
    snap = run_dashboard_simulation(
        sim_mode="Live Read-Only", api_key="", rest_base_url="https://api.predict.fun"
    )
    assert "error" in snap["summary"]
    assert snap["markets"] == []
    assert snap["signals"] == []
    assert snap["summary"]["orders_submitted"] == 0


def test_live_snapshot_accepts_keyless_testnet_api_alias(monkeypatch):
    import northline.adapters.predict_fun as adapter_module

    class EmptyAdapter:
        request_count = 0
        retry_count = 0
        last_latency_ms = 0
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == ""
        def list_markets(self, limit=100):
            return []
        def get_orderbook(self, market_id):
            raise AssertionError("No market should require an orderbook")
        def close(self):
            pass

    monkeypatch.delenv("PREDICT_FUN_API_KEY", raising=False)
    monkeypatch.setattr(adapter_module, "PredictFunReadOnlyAdapter", EmptyAdapter)
    snap = run_dashboard_simulation(
        sim_mode="Live Read-Only", api_key="", rest_base_url="https://testnet-api.predict.fun"
    )
    assert "error" not in snap["summary"]
    assert snap["summary"]["search"]["markets_listed"] == 0
    assert snap["signals"] == []


def test_live_mode_reads_api_key_from_environment(monkeypatch):
    import northline.adapters.predict_fun as adapter_module

    class EmptyAdapter:
        request_count = 0
        retry_count = 0
        last_latency_ms = 0
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "mock-env-key"
        def list_markets(self, limit=100):
            return []
        def get_orderbook(self, market_id):
            raise AssertionError("No market should require an orderbook")
        def close(self):
            pass

    monkeypatch.setenv("PREDICT_FUN_API_KEY", "mock-env-key")
    monkeypatch.setattr(adapter_module, "PredictFunReadOnlyAdapter", EmptyAdapter)
    snap = run_dashboard_simulation(
        sim_mode="Live Read-Only", api_key="", rest_base_url="https://api.predict.fun"
    )
    assert "error" not in snap["summary"]
    assert snap["summary"]["search"]["markets_listed"] == 0


def test_legacy_dry_run_mode_is_not_available():
    snap = run_dashboard_simulation(sim_mode="Live Dry Run")
    assert "Unsupported data mode" in snap["summary"]["error"]
    assert snap["signals"] == []
    assert "trades" not in snap


def test_deterministic_snapshot_has_quality_signals_and_no_trade_fields():
    snap = run_dashboard_simulation(sim_mode="Deterministic", seed=42)
    for key in ("summary", "markets", "signals", "books", "alerts"):
        assert key in snap
    assert snap["signals"]
    assert "opportunities" not in snap
    assert "trades" not in snap
    assert all(signal["directional_recommendation"] is None for signal in snap["signals"])
    assert all("meets_quality_criteria" in signal for signal in snap["signals"])
    assert snap["summary"]["markets_meeting_quality_criteria"] + snap["summary"]["markets_below_quality_criteria"] == len(snap["signals"])
    assert snap["summary"]["orders_submitted"] == 0


def test_realistic_faults_report_crossed_and_stale_books():
    snap = run_dashboard_simulation(sim_mode="Realistic faults", seed=42)
    kinds = {alert["kind"] for alert in snap["alerts"]}
    assert "crossed" in kinds
    assert "stale" in kinds
    assert all(signal["market_id"] not in (1, 2) for signal in snap["signals"])
