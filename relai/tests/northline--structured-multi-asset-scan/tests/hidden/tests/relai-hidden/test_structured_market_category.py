from northline.ui import market_category


def test_category_uses_structured_underlying_not_misleading_title():
    assert market_category({"underlying": "ETH", "title": "BNB sporting event"}) == "Crypto"
