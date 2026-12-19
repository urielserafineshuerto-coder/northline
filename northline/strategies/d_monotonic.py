"""Strategy D — Cross-Expiration Monotonic Touch.

If a nearer-expiration market prices YES above a farther-expiration
market for the same underlying/threshold, the farther YES is cheap
relative to the nearer (monotonicity violation). Buys the cheap leg.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from northline.canonical import CanonicalMarket
from northline.orderbook import OrderBook, OrderBookError, validate_book
from northline.strategies._common import fee_for_market, make_opportunity

ZERO = Decimal("0")


def scan(
    books: dict[int, OrderBook],
    markets: dict[int, CanonicalMarket] | None = None,
    **kwargs: Any,
) -> list[Any]:
    if not markets or len(markets) < 2:
        return []
    opps: list[Any] = []
    mids = sorted(books)
    for i in range(len(mids)):
        for j in range(i + 1, len(mids)):
            a, b = markets.get(mids[i]), markets.get(mids[j])
            if a is None or b is None:
                continue
            if a.underlying != b.underlying or a.threshold != b.threshold:
                continue
            try:
                validate_book(books[mids[i]])
                validate_book(books[mids[j]])
            except OrderBookError:
                continue
            # Compare best YES asks; buy the cheaper (monotonic violation).
            ba = books[mids[i]].best_ask
            bb = books[mids[j]].best_ask
            if ba is None or bb is None or ba.price == bb.price:
                continue
            cheap_mid, cheap_book = (mids[i], books[mids[i]]) if ba.price < bb.price else (mids[j], books[mids[j]])
            from northline.orderbook import walk_order_book
            from northline.scenarios import Leg

            qty = Decimal("10")
            market_fee_bps = fee_for_market(cheap_mid, kwargs.get("market_fee_bps"), Decimal("100"))
            walk = walk_order_book(cheap_book, "BUY", qty, fee_bps=market_fee_bps)
            if not walk.fully_filled:
                continue
            legs = [Leg(cheap_mid, "YES", walk.net_shares, walk.gross_collateral)]
            opp = make_opportunity(
                strategy="D",
                market_ids=(cheap_mid,),
                legs=legs,
                gross_cost=walk.gross_collateral,
                payout=walk.net_shares,
                size_shares=qty,
            )
            # Monotonic touch is directional (not worst-case guaranteed);
            # mark verified only if scenario engine proves profit.
            if opp.guaranteed_profit > ZERO:
                opps.append(opp)
    return opps
