"""Property-style invariant tests (deterministic, no hypothesis needed)."""

from decimal import Decimal

from northline.orderbook import OrderBook, PriceLevel, complement_price, derive_no_book


def test_yes_plus_no_always_one():
    for price in ("0.001", "0.250", "0.500", "0.750", "0.999"):
        p = Decimal(price)
        assert p + complement_price(p, 3) == Decimal("1")


def test_no_book_mirror():
    book = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.400"), Decimal("10")), PriceLevel(Decimal("0.390"), Decimal("10"))),
        asks=(PriceLevel(Decimal("0.420"), Decimal("10")), PriceLevel(Decimal("0.430"), Decimal("10"))),
        timestamp_ms=1,
        decimal_precision=3,
    )
    no = derive_no_book(book)
    # NO bids derive from YES asks; NO asks from YES bids.
    assert no.best_bid.price == Decimal("0.580")  # 1 - 0.420
    assert no.best_ask.price == Decimal("0.600")  # 1 - 0.400
    # Mirrored book is still valid (bid < ask).
    assert no.best_bid.price < no.best_ask.price
