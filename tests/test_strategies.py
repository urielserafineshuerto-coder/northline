"""Strategy A–E smoke tests and invalid-book rejection."""

from decimal import Decimal
import time

from northline.canonical import CanonicalMarket
from northline.engine import Engine
from northline.orderbook import OrderBook, PriceLevel, parse_orderbook
from northline.strategies import STRATEGIES


def _book(mid: int, bid: str, ask: str) -> OrderBook:
    return OrderBook(
        market_id=mid,
        bids=(PriceLevel(Decimal(bid), Decimal("500")),),
        asks=(PriceLevel(Decimal(ask), Decimal("500")),),
        timestamp_ms=int(time.time() * 1000),
        decimal_precision=3,
    )


def _market(mid: int, title: str) -> CanonicalMarket:
    return CanonicalMarket(
        market_id=mid,
        title=title,
        underlying="BNB",
        resolution_source="bnb-oracle",
        tie_break_rule="none",
        void_policy="void",
        observation_mode="spot",
        window_start="2026-01-01T00:00:00Z",
        window_end="2026-01-01T01:00:00Z",
        threshold=Decimal("600"),
    )


def test_strategy_a_rejects_arbitrage_on_valid_book():
    # In a valid one-book YES/NO complement, askYES + askNO = 1 + spread.
    opps = STRATEGIES["A"]({1: _book(1, "0.390", "0.400")})
    assert opps == []


def test_strategy_c_proves_cross_market_dislocation():
    books = {1: _book(1, "0.390", "0.400"), 2: _book(2, "0.600", "0.610")}
    markets = {1: _market(1, "BNB up"), 2: _market(2, "unrelated title")}
    opps = STRATEGIES["C"](books, markets)
    assert len(opps) == 1
    assert opps[0].verified is True
    assert opps[0].guaranteed_profit > 0
    assert opps[0].market_ids == (1, 2)


def test_strategy_c_uses_each_market_fee_rate():
    books = {1: _book(1, "0.390", "0.400"), 2: _book(2, "0.600", "0.610")}
    markets = {1: _market(1, "display A"), 2: _market(2, "display B")}
    uniform = STRATEGIES["C"](books, markets, market_fee_bps={1: Decimal("100"), 2: Decimal("100")})
    mixed = STRATEGIES["C"](books, markets, market_fee_bps={1: Decimal("100"), 2: Decimal("500")})
    assert uniform and mixed
    assert mixed[0].guaranteed_profit < uniform[0].guaranteed_profit


def test_unproven_cross_market_pair_never_verifies():
    books = {1: _book(1, "0.390", "0.400"), 2: _book(2, "0.600", "0.610")}
    a = _market(1, "BNB up")
    b = CanonicalMarket(**{**a.__dict__, "market_id": 2, "underlying": "ETH"})
    assert STRATEGIES["C"](books, {1: a, 2: b}) == []


def test_engine_filters_crossed_books_before_trade_scan():
    crossed = _book(1, "0.600", "0.550")
    result = Engine().scan_once({1: crossed})
    assert result.opportunities == []
    assert any(alert.kind == "crossed" for alert in result.alerts)


def test_stale_books_never_reach_arbitrage_strategies():
    stale = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.390"), Decimal("500")),),
        asks=(PriceLevel(Decimal("0.400"), Decimal("500")),),
        timestamp_ms=1,
        decimal_precision=3,
    )
    result = Engine().scan_once({1: stale})
    assert result.opportunities == []
    assert any(alert.kind == "stale" for alert in result.alerts)


def test_old_exchange_update_is_not_mistaken_for_stale_fetch():
    snapshot = parse_orderbook({"data": {
        "bids": [[0.390, 500]], "asks": [[0.400, 500]], "updateTimestampMs": 1,
    }}, 1)
    result = Engine().scan_once({1: snapshot})
    assert not any(alert.kind == "stale" for alert in result.alerts)


def test_far_future_book_is_not_treated_as_fresh():
    future = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.390"), Decimal("500")),),
        asks=(PriceLevel(Decimal("0.400"), Decimal("500")),),
        timestamp_ms=int(time.time() * 1000) + 60_000,
        decimal_precision=3,
    )
    result = Engine().scan_once({1: future})
    assert result.opportunities == []
    assert any(alert.kind == "stale" for alert in result.alerts)


def test_explicit_empty_strategy_selection_runs_nothing():
    result = Engine().scan_once({}, strategies=[])
    assert result.opportunities == []
    assert result.alerts == []
