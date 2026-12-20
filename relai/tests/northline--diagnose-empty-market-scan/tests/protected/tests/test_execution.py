"""Execution accounting for sells and proven shared settlements."""

from decimal import Decimal

from northline.orderbook import OrderBook, PriceLevel, walk_order_book
from northline.scenarios import Leg, evaluate_legs


def test_sell_fee_is_collateral_and_net_proceeds():
    book = OrderBook(
        market_id=1,
        bids=(PriceLevel(Decimal("0.600"), Decimal("100")),),
        asks=(PriceLevel(Decimal("0.610"), Decimal("100")),),
        decimal_precision=3,
    )
    result = walk_order_book(book, "SELL", Decimal("10"), fee_bps=Decimal("100"))
    assert result.gross_collateral == Decimal("6.000")
    assert result.total_fee_collateral == Decimal("0.040000")
    assert result.net_shares == Decimal("10")


def test_independent_markets_not_collapsed_without_proof():
    legs = [
        Leg(1, "YES", Decimal("10"), Decimal("4")),
        Leg(2, "YES", Decimal("-10"), Decimal("-6")),
    ]
    independent = evaluate_legs(legs)
    grouped = evaluate_legs(legs, settlement_groups={1: "same", 2: "same"})
    assert independent.verified is False
    assert grouped.verified is True
    assert grouped.guaranteed_profit == Decimal("2")
