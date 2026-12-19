"""Shared YES-indexed order book with exact Decimal complement.

Predict.fun stores one book per market priced on YES (indexSet 1).
NO is derived by exact complement so YES + NO == 1 at every level:
  NO_ask = 1 - YES_bid,  NO_bid = 1 - YES_ask.
Every WebSocket message is a full snapshot replacement; settlementsPending
depth is excluded from executable liquidity.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, getcontext
import time
from typing import Any, Iterable

getcontext().prec = 28

ONE = Decimal("1")
ZERO = Decimal("0")


class OrderBookError(ValueError):
    """Raised for crossed, stale, or precision-violating books."""


@dataclass(frozen=True)
class PriceLevel:
    price: Decimal  # YES-axis price in (0, 1)
    shares: Decimal  # resting size in shares

    @property
    def notional(self) -> Decimal:
        return self.price * self.shares


@dataclass(frozen=True)
class OrderBook:
    """Canonical YES-indexed book (indexSet 1)."""

    market_id: int
    bids: tuple[PriceLevel, ...]  # best (highest) first
    asks: tuple[PriceLevel, ...]  # best (lowest) first
    timestamp_ms: int = 0  # venue's last book-update timestamp
    decimal_precision: int = 3
    received_at_ms: int = 0  # local time this full snapshot was received

    @property
    def best_bid(self) -> PriceLevel | None:
        return self.bids[0] if self.bids else None

    @property
    def best_ask(self) -> PriceLevel | None:
        return self.asks[0] if self.asks else None

    @property
    def mid(self) -> Decimal | None:
        bb, ba = self.best_bid, self.best_ask
        if bb is None or ba is None:
            return None
        return (bb.price + ba.price) / Decimal("2")

    @property
    def spread_bps(self) -> Decimal | None:
        bb, ba = self.best_bid, self.best_ask
        if bb is None or ba is None:
            return None
        mid = self.mid
        if mid is None or mid == ZERO:
            return None
        return (ba.price - bb.price) / mid * Decimal("10000")


@dataclass(frozen=True)
class WalkResult:
    """Depth-walk fill for a requested quantity."""

    filled_quantity: Decimal
    gross_collateral: Decimal  # cash cost (buy) / proceeds (sell)
    net_shares: Decimal  # shares after BUY share-deducted fees
    total_fee_shares: Decimal
    total_fee_collateral: Decimal
    vwap: Decimal
    levels_consumed: int
    fully_filled: bool


def _to_decimal(value: Any) -> Decimal:
    # Accept float/int/str from JSON without binary-float contamination:
    # floats are converted via str() so 0.492 stays exactly 0.492.
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def complement_price(price: Decimal, decimal_precision: int) -> Decimal:
    """Exact complement at the market's decimal precision.

    Mirrors the backend formula: (10^p - round(price*10^p)) / 10^p,
    computed in Decimal so YES + NO == 1 exactly.
    """
    if not 0 <= decimal_precision <= 18:
        raise OrderBookError(f"Invalid decimal precision: {decimal_precision}")
    if not price.is_finite() or not ZERO <= price <= ONE:
        raise OrderBookError(f"Price must be finite and within [0,1]: {price}")
    factor = Decimal(10) ** decimal_precision
    scaled = (price * factor).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return (factor - scaled) / factor


def _parse_levels(raw: Iterable[Any] | None) -> tuple[PriceLevel, ...]:
    levels: list[PriceLevel] = []
    for item in raw or []:
        if isinstance(item, dict):
            price_raw = item.get("price")
            shares_raw = item.get("size", item.get("shares", item.get("quantity")))
            if price_raw is None or shares_raw is None:
                raise OrderBookError(f"Malformed price level object: {item!r}")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            price_raw, shares_raw = item[0], item[1]
        else:
            raise OrderBookError(f"Malformed price level: {item!r}")
        price = _to_decimal(price_raw)
        shares = _to_decimal(shares_raw)
        if not price.is_finite() or not (ZERO < price < ONE):
            raise OrderBookError(f"Price out of (0,1): {price}")
        if not shares.is_finite():
            raise OrderBookError(f"Share size must be finite: {shares}")
        if shares <= ZERO:
            continue  # zero-size levels carry no liquidity
        levels.append(PriceLevel(price=price, shares=shares))
    return tuple(levels)


def parse_orderbook(
    payload: dict[str, Any],
    market_id: int,
    decimal_precision: int = 3,
    strict_crossed_check: bool = True,
) -> OrderBook:
    """Parse a REST/WS orderbook payload into a canonical YES book.

    ``payload`` may be the full API envelope ({"data": {...}}) or the
    inner data dict. ``settlementsPending`` is ignored (never executable).
    """
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        raise OrderBookError("Orderbook payload must be a dict")
    if isinstance(data.get("orderbook"), dict):
        data = data["orderbook"]
    bids = _parse_levels(data.get("bids"))
    asks = _parse_levels(data.get("asks"))
    # Canonical ordering: bids descending, asks ascending.
    bids = tuple(sorted(bids, key=lambda lv: lv.price, reverse=True))
    asks = tuple(sorted(asks, key=lambda lv: lv.price))
    ts = int(data.get("updateTimestampMs", 0) or 0)
    book = OrderBook(
        market_id=market_id,
        bids=bids,
        asks=asks,
        timestamp_ms=ts,
        decimal_precision=decimal_precision,
        received_at_ms=int(time.time() * 1000),
    )
    if strict_crossed_check:
        validate_book(book)
    return book


def validate_book(book: OrderBook) -> None:
    """Reject malformed, crossed, unsorted, or imprecise books."""
    if not 0 <= book.decimal_precision <= 18:
        raise OrderBookError(f"Invalid decimal precision: {book.decimal_precision}")
    for side_name, levels, reverse in (("bids", book.bids, True), ("asks", book.asks, False)):
        for lv in levels:
            if (
                not lv.price.is_finite()
                or not lv.shares.is_finite()
                or not (ZERO < lv.price < ONE)
                or lv.shares <= ZERO
            ):
                raise OrderBookError(f"Invalid {side_name} level for market {book.market_id}: {lv}")
        prices = [lv.price for lv in levels]
        if prices != sorted(prices, reverse=reverse):
            raise OrderBookError(f"{side_name} are not in best-first order for market {book.market_id}")
    if book.best_bid and book.best_ask and book.best_bid.price >= book.best_ask.price:
        raise OrderBookError(
            f"Crossed book for market {book.market_id}: "
            f"best bid {book.best_bid.price} >= best ask {book.best_ask.price}"
        )
    quantum = Decimal(10) ** -book.decimal_precision
    for lv in (*book.bids, *book.asks):
        if lv.price != lv.price.quantize(quantum):
            raise OrderBookError(
                f"Precision violation at {lv.price} (precision {book.decimal_precision})"
            )


def derive_no_book(yes_book: OrderBook) -> OrderBook:
    """Derive the NO book from the canonical YES book by exact complement."""
    p = yes_book.decimal_precision
    no_bids = tuple(
        PriceLevel(complement_price(lv.price, p), lv.shares) for lv in yes_book.asks
    )
    no_asks = tuple(
        PriceLevel(complement_price(lv.price, p), lv.shares) for lv in yes_book.bids
    )
    # After complement + side swap, re-sort best-first.
    no_bids = tuple(sorted(no_bids, key=lambda lv: lv.price, reverse=True))
    no_asks = tuple(sorted(no_asks, key=lambda lv: lv.price))
    return OrderBook(
        market_id=yes_book.market_id,
        bids=no_bids,
        asks=no_asks,
        timestamp_ms=yes_book.timestamp_ms,
        decimal_precision=p,
        received_at_ms=yes_book.received_at_ms,
    )


def _ceil_to_precision(value: Decimal, decimal_precision: int) -> Decimal:
    quantum = Decimal(10) ** -decimal_precision
    return value.quantize(quantum, rounding=ROUND_CEILING)


def walk_order_book(
    book: OrderBook,
    side: str,
    quantity: Decimal,
    *,
    fee_bps: Decimal = Decimal("100"),
    referral_discount_verified: bool = False,
    referral_discount_fraction: Decimal = Decimal("0"),
    fee_precision: int = 6,
) -> WalkResult:
    """Walk resting depth for a BUY (against asks) or SELL (against bids).

    Fees follow the exact Predict.fun engine (see fees.py): BUY fees are
    deducted in shares rounded conservatively UP. This function is the
    single source of truth — walk_multiple_sizes delegates to it so the
    two stay bit-for-bit identical.
    """
    from northline.fees import buy_fee_shares  # local import: avoid cycle

    validate_book(book)
    side = side.upper()
    if side not in ("BUY", "SELL"):
        raise OrderBookError(f"side must be BUY or SELL, got {side!r}")
    qty = _to_decimal(quantity)
    if not qty.is_finite() or qty <= ZERO:
        raise OrderBookError("quantity must be finite and positive")
    if not fee_bps.is_finite() or fee_bps < ZERO:
        raise OrderBookError("fee_bps must be finite and non-negative")
    if not 0 <= fee_precision <= 18:
        raise OrderBookError("fee_precision must be between 0 and 18")
    levels = book.asks if side == "BUY" else book.bids
    remaining = qty
    filled = ZERO
    gross = ZERO
    fee_shares_total = ZERO
    fee_collateral_total = ZERO
    levels_consumed = 0
    for lv in levels:
        if remaining <= ZERO:
            break
        take = min(remaining, lv.shares)
        gross += lv.price * take
        filled += take
        remaining -= take
        levels_consumed += 1
        if side == "BUY":
            fee_shares_total += buy_fee_shares(
                lv.price,
                take,
                fee_bps=fee_bps,
                referral_discount_verified=referral_discount_verified,
                referral_discount_fraction=referral_discount_fraction,
                precision=fee_precision,
            )
        else:
            from northline.fees import sell_fee_collateral

            fee_collateral_total += sell_fee_collateral(
                lv.price,
                take,
                fee_bps=fee_bps,
                referral_discount_verified=referral_discount_verified,
                referral_discount_fraction=referral_discount_fraction,
                precision=fee_precision,
            )
    net_shares = filled - fee_shares_total if side == "BUY" else filled
    vwap = (gross / filled) if filled > ZERO else ZERO
    return WalkResult(
        filled_quantity=filled,
        gross_collateral=gross,
        net_shares=net_shares,
        total_fee_shares=fee_shares_total,
        total_fee_collateral=fee_collateral_total,
        vwap=vwap,
        levels_consumed=levels_consumed,
        fully_filled=filled >= qty,
    )


def walk_multiple_sizes(
    book: OrderBook,
    side: str,
    sizes: Iterable[Decimal],
    **fee_kwargs: Any,
) -> dict[Decimal, WalkResult]:
    """Walk several sizes; bit-for-bit identical to repeated walk_order_book."""
    return { _to_decimal(s): walk_order_book(book, side, _to_decimal(s), **fee_kwargs) for s in sizes }
