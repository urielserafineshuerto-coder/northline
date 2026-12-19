"""Strategy A — Logical Implication: single-market YES+NO complement.

Buy YES + NO when ask(YES) + ask(NO) < 1 net of fees/buffers.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from northline.orderbook import OrderBook, OrderBookError, derive_no_book, validate_book, walk_order_book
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
    opps: list[Any] = []
    for mid, book in sorted(books.items()):
        try:
            validate_book(book)
            no_book = derive_no_book(book)
            market_fee_bps = fee_for_market(mid, kwargs.get("market_fee_bps"), fee_bps)
            yes_walk = walk_order_book(book, "BUY", quantity, fee_bps=market_fee_bps)
            no_walk = walk_order_book(no_book, "BUY", quantity, fee_bps=market_fee_bps)
        except OrderBookError:
            continue
        if not (yes_walk.fully_filled and no_walk.fully_filled):
            continue
        from northline.scenarios import Leg

        legs = [
            Leg(mid, "YES", yes_walk.net_shares, yes_walk.gross_collateral),
            Leg(mid, "NO", no_walk.net_shares, no_walk.gross_collateral),
        ]
        gross = yes_walk.gross_collateral + no_walk.gross_collateral
        payout = min(yes_walk.net_shares, no_walk.net_shares)
        slippage_bps = Decimal(str(kwargs.get("slippage_buffer_bps", "10")))
        safety_buffer = Decimal(str(kwargs.get("safety_buffer", "0.02")))
        opp = make_opportunity(
            strategy="A",
            market_ids=(mid,),
            legs=legs,
            gross_cost=gross,
            payout=payout,
            size_shares=quantity,
            slippage_buffer=gross * slippage_bps / Decimal("10000"),
            safety_buffer=safety_buffer,
        )
        if opp.net_edge_bps >= min_edge_bps and opp.guaranteed_profit > ZERO:
            opps.append(opp)
    return opps
