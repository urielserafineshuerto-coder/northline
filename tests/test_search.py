"""Automated discovery and rotating live market-search tests."""

import time

import pytest

from northline.search import scan_market_quality


class FakeAdapter:
    def __init__(self, payloads):
        self.payloads = payloads
        self.book_calls = []

    def list_markets(self, limit=100):
        return self.payloads[:limit]

    def get_orderbook(self, market_id):
        self.book_calls.append(market_id)
        if market_id == 1:
            bid, ask = "0.390", "0.400"
        elif market_id == 2:
            bid, ask = "0.600", "0.610"
        else:
            bid, ask = "0.490", "0.500"
        return {"data": {
            "marketId": market_id,
            "bids": [[bid, "500"]],
            "asks": [[ask, "500"]],
            "updateTimestampMs": int(time.time() * 1000),
        }}


def market(mid, *, underlying="BNB", status="OPEN", title="display only"):
    return {
        "id": mid,
        "title": title,
        "underlying": underlying,
        "categorySlug": "crypto",
        "decimalPrecision": 3,
        "feeRateBps": "100",
        "status": status,
    }


@pytest.mark.parametrize("market_id", [True, 1.5, float("inf")])
def test_discovery_rejects_boolean_fractional_and_nonfinite_market_ids(market_id):
    from northline.discovery import discover_markets

    assert discover_markets(payloads=[market(market_id)]) == []


@pytest.mark.parametrize(
    "precision",
    [True, False, 1.5, float("inf"), float("nan"), "not-a-precision", -1, 19],
)
def test_discovery_rejects_invalid_explicit_decimal_precision(precision):
    from northline.discovery import discover_markets

    payload = market(88)
    payload["decimalPrecision"] = precision

    assert discover_markets(payloads=[payload]) == []


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"market_limit": 10_001}, "market_limit"),
        ({"page_size": 101}, "page_size"),
        ({"market_limit": 2, "markets_per_cycle": 3}, "markets_per_cycle"),
    ],
)
def test_scanner_rejects_limits_above_the_global_bounds_before_discovery(options, message):
    class MustNotDiscover:
        def list_markets(self, limit=100):
            pytest.fail("invalid scan limits reached market discovery")

    with pytest.raises(ValueError, match=message):
        scan_market_quality(MustNotDiscover(), **options)


def test_scanner_emits_non_directional_market_quality_signals():
    adapter = FakeAdapter([market(1, title="BNB above"), market(2, title="different title")])
    result = scan_market_quality(adapter, markets_per_cycle=10)
    assert result.listed_count == 2
    assert result.eligible_count == 2
    assert result.scanned_count == 2
    assert len(result.signals) == 2
    assert all(signal.quality_score > 0 for signal in result.signals)
    assert all(signal.as_dict()["directional_recommendation"] is None for signal in result.signals)


@pytest.mark.parametrize(
    "payload",
    [
        {"id": 501, "underlying": "BNB"},
        {"id": 502, "underlying": "BNB", "status": "OPEN", "isResolved": "true"},
        {"id": 503, "underlying": "BNB", "status": "OPEN", "isActive": 0},
    ],
)
def test_discovery_fails_closed_without_explicit_active_state(payload):
    from northline.discovery import discover_markets

    assert discover_markets(payloads=[payload]) == []


def test_quality_scan_needs_no_settlement_or_relationship_metadata():
    first = market(1, title="A descriptive market name")
    second = market(2, title="A different descriptive name")
    result = scan_market_quality(FakeAdapter([first, second]), markets_per_cycle=10)
    assert len(result.signals) == 2


def test_scan_keeps_markets_below_quality_criteria_with_failure_reasons():
    class LowQualityAdapter(FakeAdapter):
        def get_orderbook(self, market_id):
            self.book_calls.append(market_id)
            return {"data": {
                "marketId": market_id,
                "bids": [["0.30", "100"]],
                "asks": [["0.50", "100"]],
                "updateTimestampMs": int(time.time() * 1000),
            }}

    result = scan_market_quality(LowQualityAdapter([market(1)]))

    assert len(result.markets) == 1
    assert len(result.signals) == 1
    assert result.signals[0].meets_quality_criteria is False
    assert set(result.signals[0].criteria_failures) == {
        "spread_above_maximum",
        "two_sided_depth_below_minimum",
    }
    diagnostics = result.diagnostics()
    assert diagnostics["markets_meeting_quality_criteria"] == 0
    assert diagnostics["markets_below_quality_criteria"] == 1


def test_market_quality_scan_keeps_rotating_slice_bounded():
    payloads = [market(mid) for mid in range(1, 102)]
    adapter = FakeAdapter(payloads)

    result = scan_market_quality(adapter, markets_per_cycle=100, scan_offset=0)

    assert len(result.markets) == 100
    assert 1 in adapter.book_calls
    assert 101 not in adapter.book_calls
    assert result.scanned_count == 100


def test_scanner_accepts_all_structured_assets_but_rejects_unstructured_and_closed_markets():
    adapter = FakeAdapter([
        market(1), market(2, underlying="ETH"),
        market(3, status="RESOLVED"),
        {"id": 4, "title": "BNB in title only"},
    ])
    result = scan_market_quality(adapter)
    assert [m.market_id for m in result.markets] == [1, 2]
    assert adapter.book_calls == [1, 2]


def test_canonical_market_parses_predict_fee_rate_as_decimal():
    from decimal import Decimal
    from northline.canonical import from_market_payload

    market_data = from_market_payload({
        "id": 77, "feeRateBps": "200",
        "variantData": {"priceFeedSymbol": "BNB/USD"},
    })
    assert market_data.fee_rate_bps == Decimal("200")


def test_discovery_recognizes_documented_structured_predict_crypto_symbol():
    from northline.discovery import discover_markets

    api_market = {
        "id": 77,
        "status": "REGISTERED",
        "tradingStatus": "OPEN",
        "marketVariant": "CRYPTO_UP_DOWN",
        "variantData": {
            "type": "CRYPTO_UP_DOWN",
            "priceFeedSymbol": "BNB/USD",
        },
    }
    discovered = discover_markets(payloads=[api_market])
    assert len(discovered) == 1
    assert discovered[0].market_id == 77
    assert discovered[0].underlying == "BNB"


def test_discovery_supports_snake_case_structured_feed_symbol():
    from northline.discovery import discover_markets

    api_market = {
        "id": 78,
        "status": "REGISTERED",
        "trading_status": "OPEN",
        "variant_data": {
            "type": "CRYPTO_UP_DOWN",
            "price_feed_symbol": "BINANCE:BNBUSDT",
        },
    }
    discovered = discover_markets(payloads=[api_market])
    assert len(discovered) == 1
    assert discovered[0].underlying == "BNB"


def test_discovery_supports_structured_asset_field_aliases_and_compact_feed_pairs():
    from northline.discovery import discover_markets

    payloads = [
        {"id": 91, "status": "OPEN", "asset_symbol": "SOL"},
        {"id": 92, "status": "OPEN", "variant_data": {"price_feed_symbol": "BINANCE:XRPUSDT"}},
    ]
    discovered = discover_markets(payloads=payloads)
    assert [(market.market_id, market.underlying) for market in discovered] == [
        (91, "SOL"), (92, "XRP"),
    ]


def test_discovery_keeps_predict_statuses_that_still_accept_orders():
    from northline.discovery import discover_markets

    for status in ("REGISTERED", "PRICE_PROPOSED", "PRICE_DISPUTED", "UNPAUSED"):
        payload = {"id": 90, "status": status, "tradingStatus": "OPEN",
                  "variantData": {"priceFeedSymbol": "BNB/USD"}}
        assert [m.market_id for m in discover_markets(payloads=[payload])] == [90]


def test_explicit_asset_allowlist_rejects_other_assets_and_non_open_markets():
    from northline.discovery import discover_markets

    payloads = [
        {"id": 77, "status": "REGISTERED", "tradingStatus": "OPEN",
         "variantData": {"priceFeedSymbol": "BTC/USD"}},
        {"id": 78, "status": "REGISTERED", "tradingStatus": "PAUSED",
         "variantData": {"priceFeedSymbol": "BNB/USD"}},
    ]
    assert discover_markets(payloads=payloads, allowed_assets=("BNB",)) == []


def test_search_reports_asset_counts_when_configured_allowlist_has_no_match():
    adapter = FakeAdapter([
        {"id": 1, "status": "OPEN", "variant_data": {"price_feed_symbol": "BTC/USD"}},
        {"id": 2, "status": "OPEN", "title": "BNB market title is not structured metadata"},
    ])
    result = scan_market_quality(adapter, allowed_assets=("BNB",))
    diagnostics = result.diagnostics()
    assert result.listed_count == 2
    assert result.eligible_count == 0
    assert result.scanned_count == 0
    assert diagnostics["structured_underlying_counts"] == {"BTC": 1, "unclassified": 1}
    assert adapter.book_calls == []


def test_market_scan_rotates_bounded_slice():
    payloads = [market(1), market(2), market(3)]
    adapter = FakeAdapter(payloads)
    first = scan_market_quality(adapter, markets_per_cycle=2, scan_offset=0)
    second = scan_market_quality(adapter, markets_per_cycle=2, scan_offset=first.next_scan_offset)
    assert [m.market_id for m in first.markets] == [1, 2]
    assert [m.market_id for m in second.markets] == [3, 1]
    assert first.next_scan_offset == 2
    assert second.next_scan_offset == 1
    assert first.diagnostics()["coverage_complete"] is False


def test_full_default_cycle_reports_complete_market_coverage():
    payloads = [market(mid) for mid in range(1, 6)]
    result = scan_market_quality(FakeAdapter(payloads))

    diagnostics = result.diagnostics()
    assert diagnostics["eligible_markets"] == 5
    assert diagnostics["markets_selected"] == 5
    assert diagnostics["markets_scanned"] == 5
    assert diagnostics["markets_scored"] == 5
    assert diagnostics["coverage_ratio"] == 1.0
    assert diagnostics["coverage_complete"] is True


def test_invalid_books_make_quality_coverage_incomplete():
    class StaleBookAdapter(FakeAdapter):
        def get_orderbook(self, market_id):
            payload = super().get_orderbook(market_id)
            payload["data"]["updateTimestampMs"] = 1
            return payload

    result = scan_market_quality(StaleBookAdapter([market(1)]))
    diagnostics = result.diagnostics()

    assert diagnostics["markets_scanned"] == 1
    assert diagnostics["markets_scored"] == 0
    assert diagnostics["coverage_ratio"] == 0.0
    assert diagnostics["coverage_complete"] is False


def test_truncated_universe_never_reports_complete_coverage():
    class TruncatedAdapter(FakeAdapter):
        market_cache_truncated = True

        def list_all_markets(self, *, max_markets, page_size):
            return [market(1)]

    diagnostics = scan_market_quality(TruncatedAdapter([])).diagnostics()
    assert diagnostics["universe_truncated"] is True
    assert diagnostics["coverage_complete"] is False


def test_scanner_chunks_batched_orderbooks_at_documented_limit():
    class BatchAdapter(FakeAdapter):
        def __init__(self, payloads):
            super().__init__(payloads)
            self.batch_sizes = []
        def get_orderbooks(self, market_ids):
            self.batch_sizes.append(len(market_ids))
            return {
                mid: {"data": {
                    "marketId": mid, "bids": [["0.40", "20"]],
                    "asks": [["0.60", "20"]],
                    "updateTimestampMs": int(time.time() * 1000),
                }}
                for mid in market_ids
            }

    class NoopEngine:
        def scan_once(self, books, markets):
            return type("Result", (), {"signals": [], "alerts": []})()

    adapter = BatchAdapter([market(i) for i in range(1, 121)])
    result = scan_market_quality(adapter, markets_per_cycle=120, engine=NoopEngine())
    assert sorted(adapter.batch_sizes) == [20, 100]
    assert result.scanned_count == 120


def test_scanner_fetches_multiple_orderbook_batches_concurrently():
    from threading import Barrier, Lock

    class ConcurrentBatchAdapter(FakeAdapter):
        supports_concurrent_orderbook_batches = True

        def __init__(self, payloads):
            super().__init__(payloads)
            self.batch_sizes = []
            self.lock = Lock()
            self.barrier = Barrier(3)
        def get_orderbooks(self, market_ids):
            with self.lock:
                self.batch_sizes.append(len(market_ids))
            self.barrier.wait(timeout=1)
            return {
                mid: {"data": {
                    "marketId": mid, "bids": [["0.40", "20"]],
                    "asks": [["0.60", "20"]],
                    "updateTimestampMs": int(time.time() * 1000),
                }}
                for mid in market_ids
            }

    class NoopEngine:
        def scan_once(self, books, markets):
            return type("Result", (), {"signals": [], "alerts": []})()

    payloads = [market(mid) for mid in range(1, 202)]
    adapter = ConcurrentBatchAdapter(payloads)

    result = scan_market_quality(
        adapter, market_limit=300, markets_per_cycle=201, engine=NoopEngine()
    )

    assert sorted(adapter.batch_sizes) == [1, 100, 100]
    assert result.scanned_count == 201


def test_empty_universe_returns_empty_result():
    result = scan_market_quality(FakeAdapter([market(1, underlying="ETH")]), allowed_assets=("BNB",))
    assert result.eligible_count == 0
    assert result.books == {}
    assert result.signals == ()


def test_live_hunter_snapshot_contains_only_market_quality_signals():
    from northline.dashboard_data import run_dashboard_simulation

    fake = FakeAdapter([market(1), market(2)])
    snapshot = run_dashboard_simulation(
        sim_mode="Live Read-Only",
        rest_base_url="https://api-testnet.predict.fun",
        api_key="",
        live_adapter=fake,
    )
    assert snapshot["summary"]["mode"] == "Live Read-Only"
    assert snapshot["summary"]["search"]["eligible_markets"] == 2
    assert snapshot["summary"]["search"]["markets_scanned"] == 2
    assert len(snapshot["signals"]) == 2
    assert "opportunities" not in snapshot
    assert "trades" not in snapshot
    assert fake.book_calls == [1, 2]


def test_exact_fit_directory_is_not_reported_as_truncated():
    from northline.adapters.predict_fun import PredictFunReadOnlyAdapter

    adapter = PredictFunReadOnlyAdapter()
    pages = {
        None: ([{"id": i} for i in range(1, 101)], "c1"),
        "c1": ([{"id": i} for i in range(101, 201)], None),
    }
    adapter._list_market_page = lambda limit, cursor=None, status="OPEN": pages[cursor]
    rows = adapter.list_all_markets(max_markets=200, page_size=100)
    assert len(rows) == 200
    assert adapter.market_cache_truncated is False


def test_directory_with_more_pages_than_limit_is_truncated():
    from northline.adapters.predict_fun import PredictFunReadOnlyAdapter

    adapter = PredictFunReadOnlyAdapter()
    pages = {
        None: ([{"id": i} for i in range(1, 101)], "c1"),
        "c1": ([{"id": i} for i in range(101, 201)], "c2"),
    }
    adapter._list_market_page = lambda limit, cursor=None, status="OPEN": pages[cursor]
    adapter.list_all_markets(max_markets=200, page_size=100)
    assert adapter.market_cache_truncated is True
