from northline.search import search_opportunities

class Adapter:
    def __init__(self):
        self.book_calls = []
    def list_markets(self, limit=100):
        return [
            {"id": 1, "status": "OPEN", "variantData": {"priceFeedSymbol": "BTC/USD"}},
            {"id": 2, "status": "OPEN", "title": "BNB title only"},
        ]
    def get_orderbook(self, market_id):
        self.book_calls.append(market_id)
        raise AssertionError("ineligible markets must not request books")

def test_empty_bnb_scan_reports_documented_structured_diagnostics_without_title_inference():
    adapter = Adapter()
    result = search_opportunities(adapter)
    assert result.listed_count == 2
    assert result.eligible_count == 0
    assert result.scanned_count == 0
    assert result.diagnostics()["structured_underlying_counts"] == {"BTC": 1, "unclassified": 1}
    assert adapter.book_calls == []
