"""Order-book snapshot parsing, precision, and integrity tests."""

from decimal import Decimal
import time

import pytest

from northline.orderbook import OrderBook, OrderBookError, PriceLevel, parse_orderbook, validate_book


def test_crossed_book_rejected():
    payload = {"data": {"marketId": 1, "bids": [[0.60, 10]], "asks": [[0.55, 10]]}}
    with pytest.raises(OrderBookError, match="Crossed book"):
        parse_orderbook(payload, 1)


def test_parser_does_not_silently_sort_venue_levels():
    payload = {"data": {
        "marketId": 1,
        "bids": [[0.48, 10], [0.49, 10]],
        "asks": [[0.52, 10], [0.51, 10]],
    }}
    with pytest.raises(OrderBookError, match="not in best-first order"):
        parse_orderbook(payload, 1)


def test_parser_rejects_missing_or_mismatched_response_market_id():
    valid_book = {"bids": [[0.49, 10]], "asks": [[0.51, 10]]}
    with pytest.raises(OrderBookError, match="invalid or missing market ID"):
        parse_orderbook({"data": valid_book}, 1)
    with pytest.raises(OrderBookError, match="does not match requested market"):
        parse_orderbook({"data": {**valid_book, "marketId": 2}}, 1)


@pytest.mark.parametrize("timestamp", [True, -1, 1.5, float("inf"), "not-a-time"])
def test_parse_orderbook_rejects_malformed_update_timestamp(timestamp):
    payload = {"data": {
        "marketId": 1,
        "bids": [[0.49, 10]],
        "asks": [[0.51, 10]],
        "updateTimestampMs": timestamp,
    }}
    with pytest.raises(OrderBookError, match="update timestamp"):
        parse_orderbook(payload, 1)


def test_receive_timestamp_is_separate_from_last_exchange_update():
    book = parse_orderbook({"data": {
        "marketId": 1,
        "bids": [[0.49, 10]], "asks": [[0.51, 10]], "updateTimestampMs": 1,
    }}, 1)
    assert book.timestamp_ms == 1
    assert abs(int(time.time() * 1000) - book.received_at_ms) < 1000


def test_parse_documented_object_level_shape():
    payload = {"data": {"orderbook": {
        "marketId": 1,
        "bids": [{"price": "0.490", "size": "10"}],
        "asks": [{"price": "0.510", "size": "12"}],
        "updateTimestampMs": 123,
    }}}
    book = parse_orderbook(payload, 1)
    assert book.best_bid.price == Decimal("0.490")
    assert book.best_bid.shares == Decimal("10")
    assert book.best_ask.shares == Decimal("12")


def test_pending_settlement_levels_are_not_included_in_snapshot():
    payload = {"data": {
        "marketId": 1,
        "bids": [[0.49, 10]],
        "asks": [[0.51, 10]],
        "settlementsPending": {"bids": [[0.50, 9999]], "asks": [[0.50, 9999]]},
    }}
    book = parse_orderbook(payload, 1)
    assert book.best_bid.price == Decimal("0.49")
    assert book.best_ask.price == Decimal("0.51")


def test_unsorted_manual_book_rejected():
    malformed = OrderBook(
        market_id=9,
        bids=(PriceLevel(Decimal("0.480"), Decimal("10")), PriceLevel(Decimal("0.490"), Decimal("10"))),
        asks=(PriceLevel(Decimal("0.510"), Decimal("10")),),
        decimal_precision=3,
    )
    with pytest.raises(OrderBookError):
        validate_book(malformed)
