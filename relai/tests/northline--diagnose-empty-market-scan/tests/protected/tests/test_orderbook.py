"""Orderbook invariants: complement, crossed rejection, walk identity."""

from decimal import Decimal

import pytest

from northline.orderbook import (
    OrderBook,
    OrderBookError,
    PriceLevel,
    complement_price,
    derive_no_book,
    parse_orderbook,
    walk_multiple_sizes,
    walk_order_book,
)


def _book() -> OrderBook:
    return OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.490"), Decimal("100")),),
        asks=(PriceLevel(Decimal("0.492"), Decimal("100")),),
        timestamp_ms=1,
        decimal_precision=3,
    )


def test_complement_exact():
    assert complement_price(Decimal("0.492"), 3) == Decimal("0.508")
    assert complement_price(Decimal("0.491"), 3) == Decimal("0.509")
    # YES + NO == 1 exactly
    p = Decimal("0.492")
    assert p + complement_price(p, 3) == Decimal("1")


def test_derive_no_book_swaps_sides():
    no = derive_no_book(_book())
    assert no.best_bid.price == Decimal("0.508")  # 1 - 0.492
    assert no.best_ask.price == Decimal("0.510")  # 1 - 0.490


def test_crossed_book_rejected():
    payload = {"data": {"bids": [[0.60, 10]], "asks": [[0.55, 10]]}}
    with pytest.raises(OrderBookError):
        parse_orderbook(payload, 1)


def test_receive_timestamp_is_separate_from_last_exchange_update():
    import time

    book = parse_orderbook({"data": {
        "bids": [[0.49, 10]], "asks": [[0.51, 10]], "updateTimestampMs": 1,
    }}, 1)
    assert book.timestamp_ms == 1
    assert abs(int(time.time() * 1000) - book.received_at_ms) < 1000


def test_parse_documented_object_level_shape():
    payload = {"data": {"orderbook": {
        "bids": [{"price": "0.490", "size": "10"}],
        "asks": [{"price": "0.510", "size": "12"}],
        "updateTimestampMs": 123,
    }}}
    book = parse_orderbook(payload, 1)
    assert book.best_bid.price == Decimal("0.490")
    assert book.best_bid.shares == Decimal("10")
    assert book.best_ask.shares == Decimal("12")


def test_parse_excludes_settlements_pending():
    payload = {
        "data": {
            "bids": [[0.49, 10]],
            "asks": [[0.51, 10]],
            "settlementsPending": {"bids": [[0.50, 9999]], "asks": [[0.50, 9999]]},
        }
    }
    book = parse_orderbook(payload, 1)
    assert book.best_bid.price == Decimal("0.49")
    assert book.best_ask.price == Decimal("0.51")


def test_walk_multiple_sizes_identical():
    book = _book()
    sizes = [Decimal("10"), Decimal("50"), Decimal("100")]
    multi = walk_multiple_sizes(book, "BUY", sizes)
    for s in sizes:
        single = walk_order_book(book, "BUY", s)
        assert multi[s] == single
        assert multi[s].filled_quantity == single.filled_quantity
        assert multi[s].gross_collateral == single.gross_collateral
        assert multi[s].net_shares == single.net_shares
        assert multi[s].total_fee_shares == single.total_fee_shares
        assert multi[s].vwap == single.vwap
        assert multi[s].levels_consumed == single.levels_consumed


def test_walk_partial_fill():
    book = _book()
    result = walk_order_book(book, "BUY", Decimal("500"))
    assert result.filled_quantity == Decimal("100")
    assert result.fully_filled is False


def test_unsorted_manual_book_rejected():
    from northline.orderbook import validate_book

    malformed = OrderBook(
        market_id=9,
        bids=(PriceLevel(Decimal("0.480"), Decimal("10")), PriceLevel(Decimal("0.490"), Decimal("10"))),
        asks=(PriceLevel(Decimal("0.510"), Decimal("10")),),
        decimal_precision=3,
    )
    with pytest.raises(OrderBookError):
        validate_book(malformed)
