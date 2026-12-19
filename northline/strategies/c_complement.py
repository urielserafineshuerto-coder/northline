"""Strategy C — proven identical-market YES/NO complement dislocation.

When structured settlement fields prove two markets resolve identically,
buy YES on the cheaper market and NO on the richer market. This is a
long-only bundle: one outcome pays in either shared settlement scenario.
No shorting or title-based matching is used.
"""

from __future__ import annotations

from decimal import Decimal
import time
from typing import Any

from northline.canonical import CanonicalMarket
from northline.orderbook import OrderBook, OrderBookError, derive_no_book, validate_book, walk_order_book
from northline.relationships import prove_relationship
from northline.scenarios import Leg
from northline.strategies._common import fee_for_market, make_opportunity

ZERO = Decimal("0")


def scan(
    books: dict[int, OrderBook],
    markets: dict[int, CanonicalMarket] | None = None,
    *,
    quantity: Decimal = Decimal("10"),
    fee_bps: Decimal = Decimal("100"),
    min_edge_bps: Decimal = Decimal("100"),
    **kwargs: Any,
) -> list[Any]:
    if not markets or len(books) < 2 or quantity <= ZERO:
        return []
    opps: list[Any] = []
    mids = sorted(mid for mid in books if mid in markets)
    for idx, first_id in enumerate(mids):
        for second_id in mids[idx + 1 :]:
            proof = prove_relationship(markets[first_id], markets[second_id])
            if not proof.proven or proof.kind != "identical":
                continue
            try:
                validate_book(books[first_id])
                validate_book(books[second_id])
            except OrderBookError:
                continue
            now_ms = int(kwargs.get("now_ms", time.time() * 1000))
            max_age_ms = float(kwargs.get("max_staleness_ms", 2500.0))
            if any(
                not (books[mid].received_at_ms or books[mid].timestamp_ms)
                or abs(now_ms - (books[mid].received_at_ms or books[mid].timestamp_ms)) > max_age_ms
                for mid in (first_id, second_id)
            ):
                continue
            # A shared YES/NO outcome bundle has two possible directions.
            market_fee_map = kwargs.get("market_fee_bps")
            for yes_id, no_id in ((first_id, second_id), (second_id, first_id)):
                yes_fee_bps = fee_for_market(yes_id, market_fee_map, fee_bps)
                no_fee_bps = fee_for_market(no_id, market_fee_map, fee_bps)
                yes = walk_order_book(books[yes_id], "BUY", quantity, fee_bps=yes_fee_bps)
                no_book = derive_no_book(books[no_id])
                no = walk_order_book(no_book, "BUY", quantity, fee_bps=no_fee_bps)
                if not yes.fully_filled or not no.fully_filled:
                    continue
                legs = [
                    Leg(yes_id, "YES", yes.net_shares, yes.gross_collateral),
                    Leg(no_id, "NO", no.net_shares, no.gross_collateral),
                ]
                slippage_bps = Decimal(str(kwargs.get("slippage_buffer_bps", "10")))
                safety_buffer = Decimal(str(kwargs.get("safety_buffer", "0.02")))
                slippage_buffer = (
                    yes.gross_collateral + no.gross_collateral
                ) * slippage_bps / Decimal("10000")
                outlay = yes.gross_collateral + no.gross_collateral
                opp = make_opportunity(
                    strategy="C",
                    market_ids=(yes_id, no_id),
                    legs=legs,
                    gross_cost=outlay,
                    payout=min(yes.net_shares, no.net_shares),
                    size_shares=quantity,
                    settlement_confidence=proof.settlement_confidence,
                    settlement_groups={yes_id: "proven-identical", no_id: "proven-identical"},
                    slippage_buffer=slippage_buffer,
                    safety_buffer=safety_buffer,
                )
                if opp.verified and opp.net_edge_bps >= min_edge_bps:
                    opps.append(opp)
    return opps
