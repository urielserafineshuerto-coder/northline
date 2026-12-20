from northline.config import default_settings, load_settings
from northline.search import search_opportunities

class Adapter:
    def __init__(self, payloads):
        self.payloads = payloads
        self.book_calls = []
    def list_markets(self, limit=100):
        return self.payloads[:limit]
    def get_orderbook(self, market_id):
        self.book_calls.append(market_id)
        return {"data": {"bids": [["0.4", "500"]], "asks": [["0.5", "500"]]}}

def markets():
    return [
        {"id": 1, "status": "OPEN", "underlying": "BNB"},
        {"id": 2, "status": "OPEN", "underlying": "ETH"},
        {"id": 3, "status": "OPEN", "title": "SOL market title only"},
        {"id": 4, "status": "RESOLVED", "underlying": "SOL"},
    ]

def test_default_settings_scans_structured_assets():
    assert default_settings().assets == ("*",)

def test_default_config_scans_structured_assets():
    assert load_settings("config.default.toml").assets == ("*",)

def test_default_scan_uses_structured_assets_without_title_inference():
    adapter = Adapter(markets())
    result = search_opportunities(adapter)
    assert [market.market_id for market in result.markets] == [1, 2]
    assert adapter.book_calls == [1, 2]

def test_explicit_allowlist_still_narrows_structured_market_universe():
    adapter = Adapter(markets())
    result = search_opportunities(adapter, allowed_assets=("BNB",))
    assert [market.market_id for market in result.markets] == [1]
    assert adapter.book_calls == [1]
