"""Presentation helper tests: category labels never inspect titles."""

from northline.ui import market_category


def test_market_category_uses_structured_metadata_only():
    assert market_category({"underlying": "BNB", "title": "NBA finals"}) == "Crypto"
    assert market_category({"underlying": "ETH", "category_slug": "sports-nba", "title": "Crypto prices"}) == "Sports"
    assert market_category({"underlying": "ETH", "category_slug": "crypto"}) == "Crypto"
    assert market_category({"underlying": "ETH", "title": "BNB sporting event"}) == "Crypto"
