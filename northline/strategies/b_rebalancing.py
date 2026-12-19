"""Strategy B — Exhaustive Rebalancing: multi-market Dutch book.

Buy every outcome across a set of mutually exclusive markets when the
sum of asks < 1 net of fees (long bundle), or sell when sum of bids > 1.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from northline.orderbook import OrderBook, OrderBookError, walk_order_book
from northline.strategies._common import fee_for_market, make_opportunity

ZERO = Decimal("0")


def scan(
    books: dict[int, OrderBook],
    *,
    quantity: Decimal = Decimal("10"),
    fee_bps: Decimal = Decimal("100"),
    min_edge_bps: Decimal = Decimal("100"),
    **kwargs: Any,
) -> list[Any]:
    if len(books) < 2:
        return []
    from northline.scenarios import Leg

    legs: list[Leg] = []
    gross = ZERO
    payout = quantity
    market_fee_map = kwargs.get("market_fee_bps")
    for mid, book in sorted(books.items()):
        try:
            market_fee_bps = fee_for_market(mid, market_fee_map, fee_bps)
            walk = walk_order_book(book, "BUY", quantity, fee_bps=market_fee_bps)
        except OrderBookError:
            return []
        if not walk.fully_filled:
            return []
        legs.append(Leg(mid, "YES", walk.net_shares, walk.gross_collateral))
        gross += walk.gross_collateral
        payout = min(payout, walk.net_shares)
    slippage_bps = Decimal(str(kwargs.get("slippage_buffer_bps", "10")))
    safety_buffer = Decimal(str(kwargs.get("safety_buffer", "0.02")))
    opp = make_opportunity(
        strategy="B",
        market_ids=tuple(sorted(books)),
        legs=legs,
        gross_cost=gross,
        payout=payout,
        size_shares=quantity,
        slippage_buffer=gross * slippage_bps / Decimal("10000"),
        safety_buffer=safety_buffer,
    )
    if opp.net_edge_bps >= min_edge_bps and opp.guaranteed_profit > ZERO:
        return [opp]
    return []
