"""Decimal-safe Predict.fun YES-axis order-book parsing and validation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, getcontext
import time
from typing import Any, Iterable

getcontext().prec = 28
ZERO = Decimal("0")
ONE = Decimal("1")


class OrderBookError(ValueError):
    """Raised for malformed, crossed, stale, or precision-violating books."""


@dataclass(frozen=True)
class PriceLevel:
    price: Decimal
    shares: Decimal

    @property
    def notional(self) -> Decimal:
        return self.price * self.shares


@dataclass(frozen=True)
class OrderBook:
    """Canonical YES-axis snapshot (best level first)."""

    market_id: int
    bids: tuple[PriceLevel, ...]
    asks: tuple[PriceLevel, ...]
    timestamp_ms: int = 0
    decimal_precision: int = 3
    received_at_ms: int = 0

    @property
    def best_bid(self) -> PriceLevel | None:
        return self.bids[0] if self.bids else None

    @property
    def best_ask(self) -> PriceLevel | None:
        return self.asks[0] if self.asks else None

    @property
    def mid(self) -> Decimal | None:
        bid, ask = self.best_bid, self.best_ask
        if bid is None or ask is None:
            return None
        return (bid.price + ask.price) / Decimal("2")

    @property
    def spread_bps(self) -> Decimal | None:
        bid, ask = self.best_bid, self.best_ask
        mid = self.mid
        if bid is None or ask is None or mid is None or mid <= ZERO:
            return None
        return (ask.price - bid.price) / mid * Decimal("10000")


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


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
        try:
            price = _to_decimal(price_raw)
            shares = _to_decimal(shares_raw)
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise OrderBookError(f"Malformed price level: {item!r}") from exc
        if not price.is_finite() or not ZERO < price < ONE:
            raise OrderBookError(f"Price out of (0,1): {price}")
        if not shares.is_finite():
            raise OrderBookError(f"Share size must be finite: {shares}")
        if shares <= ZERO:
            continue
        levels.append(PriceLevel(price, shares))
    return tuple(levels)


def _parse_update_timestamp_ms(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        raise OrderBookError("Invalid orderbook update timestamp")
    try:
        timestamp = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise OrderBookError("Invalid orderbook update timestamp") from exc
    if not timestamp.is_finite() or timestamp < ZERO or timestamp != timestamp.to_integral_value():
        raise OrderBookError("Invalid orderbook update timestamp")
    return int(timestamp)


def parse_orderbook(
    payload: dict[str, Any],
    market_id: int,
    decimal_precision: int = 3,
    strict_crossed_check: bool = True,
) -> OrderBook:
    """Parse a REST/WS response or its inner `data` object as a full snapshot."""
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        raise OrderBookError("Orderbook payload must be a dict")
    if isinstance(data.get("orderbook"), dict):
        data = data["orderbook"]
    raw_market_id = data.get("marketId", data.get("market_id"))
    if raw_market_id is None or isinstance(raw_market_id, bool):
        raise OrderBookError("Orderbook payload has an invalid or missing market ID")
    try:
        response_market_id = int(raw_market_id)
        if str(raw_market_id).strip() != str(response_market_id):
            raise ValueError("non-canonical ID")
    except (TypeError, ValueError) as exc:
        raise OrderBookError("Orderbook payload has an invalid market ID") from exc
    if response_market_id != market_id:
        raise OrderBookError(
            f"Orderbook market ID {response_market_id} does not match requested market {market_id}"
        )
    book = OrderBook(
        market_id=market_id,
        bids=_parse_levels(data.get("bids")),
        asks=_parse_levels(data.get("asks")),
        timestamp_ms=_parse_update_timestamp_ms(data.get("updateTimestampMs")),
        decimal_precision=decimal_precision,
        received_at_ms=int(time.time() * 1000),
    )
    if strict_crossed_check:
        validate_book(book)
    return book


def validate_book(book: OrderBook) -> None:
    """Reject crossed, unsorted, malformed, or precision-violating snapshots."""
    if not 0 <= book.decimal_precision <= 18:
        raise OrderBookError(f"Invalid decimal precision: {book.decimal_precision}")
    for side_name, levels, reverse in (("bids", book.bids, True), ("asks", book.asks, False)):
        for level in levels:
            if (
                not level.price.is_finite()
                or not level.shares.is_finite()
                or not ZERO < level.price < ONE
                or level.shares <= ZERO
            ):
                raise OrderBookError(f"Invalid {side_name} level for market {book.market_id}: {level}")
        prices = [level.price for level in levels]
        if prices != sorted(prices, reverse=reverse):
            raise OrderBookError(f"{side_name} are not in best-first order for market {book.market_id}")
    if book.best_bid and book.best_ask and book.best_bid.price >= book.best_ask.price:
        raise OrderBookError(
            f"Crossed book for market {book.market_id}: "
            f"best bid {book.best_bid.price} >= best ask {book.best_ask.price}"
        )
    quantum = Decimal(10) ** -book.decimal_precision
    for level in (*book.bids, *book.asks):
        if level.price != level.price.quantize(quantum):
            raise OrderBookError(
                f"Precision violation at {level.price} (precision {book.decimal_precision})"
            )
