"""Automated discovery and rotating live market-search tests."""

import time

from northline.search import search_opportunities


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
            "bids": [[bid, "500"]],
            "asks": [[ask, "500"]],
            "updateTimestampMs": int(time.time() * 1000),
        }}


def market(mid, *, underlying="BNB", status="OPEN", title="display only"):
    return {"id": mid, "title": title, "underlying": underlying,
            "resolutionSource": "bnb-oracle", "tieBreakRule": "none",
            "voidPolicy": "void", "observationMode": "spot",
            "windowStart": "2026-01-01T00:00:00Z",
            "windowEnd": "2026-01-01T01:00:00Z", "threshold": "600",
            "decimalPrecision": 3, "feeRateBps": "100", "status": status}


def test_scanner_finds_verified_cross_market_opportunity():
    adapter = FakeAdapter([market(1, title="BNB above"), market(2, title="different title")])
    result = search_opportunities(adapter, markets_per_cycle=10)
    assert result.listed_count == 2
    assert result.eligible_count == 2
    assert result.scanned_count == 2
    assert len(result.opportunities) == 1
    assert result.opportunities[0].verified is True
    assert result.opportunities[0].strategy == "C"


def test_scanner_accepts_all_structured_assets_but_rejects_unstructured_and_closed_markets():
    adapter = FakeAdapter([
        market(1), market(2, underlying="ETH"),
        market(3, status="RESOLVED"),
        {"id": 4, "title": "BNB in title only"},
    ])
    result = search_opportunities(adapter)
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
    result = search_opportunities(adapter, allowed_assets=("BNB",))
    diagnostics = result.diagnostics()
    assert result.listed_count == 2
    assert result.eligible_count == 0
    assert result.scanned_count == 0
    assert diagnostics["structured_underlying_counts"] == {"BTC": 1, "unclassified": 1}
    assert adapter.book_calls == []


def test_market_scan_rotates_bounded_slice():
    adapter = FakeAdapter([market(1), market(2), market(3)])
    first = search_opportunities(adapter, markets_per_cycle=2, scan_offset=0)
    second = search_opportunities(adapter, markets_per_cycle=2, scan_offset=first.next_scan_offset)
    assert [m.market_id for m in first.markets] == [1, 2]
    assert [m.market_id for m in second.markets] == [3, 1]
    assert first.next_scan_offset == 2
    assert second.next_scan_offset == 1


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
            return type("Result", (), {"opportunities": [], "alerts": []})()

    adapter = BatchAdapter([market(i) for i in range(1, 121)])
    result = search_opportunities(adapter, markets_per_cycle=120, engine=NoopEngine())
    assert adapter.batch_sizes == [100, 20]
    assert result.scanned_count == 120


def test_empty_universe_returns_empty_result():
    result = search_opportunities(FakeAdapter([market(1, underlying="ETH")]), allowed_assets=("BNB",))
    assert result.eligible_count == 0
    assert result.books == {}
    assert result.opportunities == ()


def test_live_dry_run_simulates_only_paper_fills_without_order_submission(monkeypatch):
    import northline.dashboard_data as dashboard_module
    from northline.dashboard_data import run_dashboard_simulation
    from northline.simulator import PaperFill

    fake = FakeAdapter([market(1), market(2)])
    simulated = []
    def fake_simulate(opportunity, *, seed):
        simulated.append(opportunity)
        return PaperFill(
            market_id=opportunity.market_ids[0],
            quantity=opportunity.size_shares,
            gross_cost=opportunity.gross_cost,
            guaranteed_profit=opportunity.guaranteed_profit,
            verified=True,
            pnl=opportunity.guaranteed_profit,
        )
    monkeypatch.setattr(dashboard_module, "simulate_opportunity", fake_simulate)
    snapshot = run_dashboard_simulation(
        sim_mode="Live Dry Run",
        rest_base_url="https://api-testnet.predict.fun",
        api_key="",
        live_adapter=fake,
    )
    assert snapshot["summary"]["mode"] == "Live Dry Run"
    assert snapshot["summary"]["dry_run"] is True
    assert snapshot["summary"]["paper_trades_executed"] == len(snapshot["trades"])
    assert snapshot["trades"]
    assert all(t["dry_run"] is True for t in snapshot["trades"])
    assert all(t["execution_mode"] == "PAPER SIMULATION ONLY — no order sent" for t in snapshot["trades"])
    assert simulated and fake.book_calls == [1, 2]


def test_live_snapshot_uses_automated_search_without_order_submission(monkeypatch):
    import northline.adapters.predict_fun as adapter_module
    from northline.dashboard_data import run_dashboard_simulation

    fake = FakeAdapter([market(1), market(2)])
    monkeypatch.setattr(adapter_module, "PredictFunReadOnlyAdapter", lambda **kwargs: fake)
    snapshot = run_dashboard_simulation(
        sim_mode="Live Read-Only",
        rest_base_url="https://api-testnet.predict.fun",
        api_key="mock-test-key",
    )
    assert snapshot["summary"]["search"]["eligible_markets"] == 2
    assert snapshot["summary"]["search"]["markets_scanned"] == 2
    assert len(snapshot["opportunities"]) == 1
    assert snapshot["trades"] == []
    assert fake.book_calls == [1, 2]
