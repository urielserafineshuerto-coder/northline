"""Read-only market and order-book quality explorer."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import time

import pandas as pd
import streamlit as st

from northline.config import load_settings


def _finite_decimal(value):
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _book_quote(book, signal, quote_key, side_key):
    for value in (book.get(quote_key), signal.get(quote_key)):
        number = _finite_decimal(value)
        if number is not None:
            return number
    levels = book.get(side_key)
    if isinstance(levels, list) and levels:
        level = levels[0]
        if isinstance(level, dict):
            return _finite_decimal(level.get("price"))
        if isinstance(level, (list, tuple)) and level:
            return _finite_decimal(level[0])
    return None


def _source_age_ms(book, signal):
    timestamp = book.get("timestamp_ms")
    if not isinstance(timestamp, bool):
        try:
            parsed = Decimal(str(timestamp))
            if parsed.is_finite() and parsed > 0 and parsed == parsed.to_integral_value():
                return abs(int(time.time() * 1000) - int(parsed))
        except (InvalidOperation, TypeError, ValueError, OverflowError):
            pass
    age = _finite_decimal(signal.get("book_age_ms"))
    return max(0, int(age)) if age is not None and age >= 0 else None


settings = load_settings()
snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
markets = [market for market in snapshot.get("markets", []) if isinstance(market, dict)]
books = snapshot.get("books", {}) if isinstance(snapshot.get("books"), dict) else {}
signals = [signal for signal in snapshot.get("signals", []) if isinstance(signal, dict)]
by_id = {str(signal.get("market_id")): signal for signal in signals}

st.title("Markets", anchor=False)
st.caption("Inspect current read-only quotes and visible depth. This page does not calculate an order or trade.")

if not markets:
    st.info("No markets are present in this snapshot.", icon=":material/storefront:")
    st.stop()

market_by_id = {str(market.get("market_id")): market for market in markets}
st.dataframe(
    [
        {
            "ID": market.get("market_id", "—"),
            "Asset": market.get("underlying", "—"),
            "Market": market.get("title", "—"),
            "Quality": by_id.get(str(market.get("market_id")), {}).get("quality_score", "—"),
            "Tier": by_id.get(str(market.get("market_id")), {}).get("quality_tier", "—"),
            "Market-quality criteria": (
                "Meets criteria"
                if by_id.get(str(market.get("market_id")), {}).get("meets_quality_criteria") is True
                else "Below criteria"
                if by_id.get(str(market.get("market_id")), {}).get("meets_quality_criteria") is False
                else "Not evaluated"
            ),
            "Criteria failures": ", ".join(
                by_id.get(str(market.get("market_id")), {}).get("criteria_failures", [])
            ),
            "Spread (bps)": by_id.get(str(market.get("market_id")), {}).get("spread_bps", "—"),
        }
        for market in markets
    ],
    width="stretch",
    hide_index=True,
)

history = [
    point for point in snapshot.get("price_history", [])
    if isinstance(point, dict) and str(point.get("market_id", "")) in market_by_id
]
if history:
    st.subheader("Price heartbeat")
    st.caption(
        "Read-only REST polling history; samples are snapshots, not a continuous stream, "
        "forecast, or execution signal."
    )
    latest_by_id = {}
    for point in history:
        key = str(point.get("market_id"))
        if key not in latest_by_id or str(point.get("timestamp_utc", "")) >= str(
            latest_by_id[key].get("timestamp_utc", "")
        ):
            latest_by_id[key] = point

    pulse_ids = sorted(
        latest_by_id,
        key=lambda mid: str(market_by_id[mid].get("title") or mid),
    )[:4]
    pulse_cols = st.columns(max(1, len(pulse_ids)))
    for col, market_id in zip(pulse_cols, pulse_ids):
        market = market_by_id[market_id]
        latest = latest_by_id[market_id]
        title = str(market.get("title") or f"Market {market_id}")
        col.metric(title, str(latest.get("mid", "—")))
        col.caption(f"ID {market_id} · {latest.get('timestamp_utc', 'time unavailable')}")

    series_ids = sorted(
        latest_by_id,
        key=lambda mid: str(market_by_id[mid].get("title") or mid),
    )
    selected_series = st.multiselect(
        "Mid-price series",
        options=series_ids,
        default=series_ids[: min(4, len(series_ids))],
        format_func=lambda mid: f"{market_by_id[mid].get('title') or 'Market'} · {mid}",
        key="market_heartbeat_series",
    )
    mid_rows = [
        {
            "timestamp_utc": point.get("timestamp_utc"),
            "market_id": str(point.get("market_id")),
            "mid": point.get("mid"),
        }
        for point in history
        if str(point.get("market_id")) in selected_series
    ]
    if mid_rows:
        mids = pd.DataFrame(mid_rows)
        mids["timestamp_utc"] = pd.to_datetime(mids["timestamp_utc"], errors="coerce", utc=True)
        mids["mid"] = pd.to_numeric(mids["mid"], errors="coerce")
        mids = mids.dropna(subset=["timestamp_utc", "mid"])
        if not mids.empty:
            mid_chart = mids.pivot_table(
                index="timestamp_utc", columns="market_id", values="mid", aggfunc="last"
            ).sort_index()
            mid_chart = mid_chart.rename(
                columns={mid: str(market_by_id[mid].get("title") or mid) for mid in selected_series}
            )
            st.line_chart(mid_chart, height=280)

    if selected_series:
        primary_id = selected_series[0]
        show_quote_band = st.toggle(
            "Show bid/mid/ask for the primary series",
            value=True,
            key="market_heartbeat_quote_band",
        )
        primary_points = [
            point for point in history if str(point.get("market_id")) == primary_id
        ]
        primary_rows = [
            {
                "timestamp_utc": point.get("timestamp_utc"),
                "Best bid": point.get("best_bid"),
                "Mid": point.get("mid"),
                "Best ask": point.get("best_ask"),
            }
            for point in primary_points
        ]
        if show_quote_band and primary_rows:
            quote_frame = pd.DataFrame(primary_rows)
            quote_frame["timestamp_utc"] = pd.to_datetime(
                quote_frame["timestamp_utc"], errors="coerce", utc=True
            )
            for column in ("Best bid", "Mid", "Best ask"):
                quote_frame[column] = pd.to_numeric(quote_frame[column], errors="coerce")
            quote_frame = quote_frame.dropna(subset=["timestamp_utc"]).set_index("timestamp_utc")
            quote_frame = quote_frame[["Best bid", "Mid", "Best ask"]].dropna(how="all").sort_index()
            if not quote_frame.empty:
                primary_title = market_by_id[primary_id].get("title") or f"Market {primary_id}"
                st.caption(f"Bid/mid/ask history · {primary_title}")
                st.line_chart(quote_frame, height=260)

        last_ticks = sorted(
            primary_points,
            key=lambda point: str(point.get("timestamp_utc", "")),
            reverse=True,
        )[:20]
        st.dataframe(
            [
                {
                    "Market": market_by_id[primary_id].get("title") or f"Market {primary_id}",
                    "Timestamp (UTC)": point.get("timestamp_utc", "—"),
                    "Best bid": point.get("best_bid", "—"),
                    "Mid": point.get("mid", "—"),
                    "Best ask": point.get("best_ask", "—"),
                }
                for point in last_ticks
            ],
            width="stretch",
            hide_index=True,
        )
else:
    st.caption("No read-only polling history is cached in this session yet.")

ids = [str(market.get("market_id")) for market in markets if str(market.get("market_id")) in books]
if not ids:
    st.info("No order-book snapshots are available to inspect.")
    st.stop()
selected_id = st.selectbox("Order book", ids, format_func=lambda mid: f"{by_id.get(mid, {}).get('underlying', '?')} · {next((m.get('title', mid) for m in markets if str(m.get('market_id')) == mid), mid)}")
raw_book = books[selected_id]
book = raw_book if isinstance(raw_book, dict) else {}
selected_market = next(market for market in markets if str(market.get("market_id")) == selected_id)
signal = by_id.get(selected_id, {})
st.subheader(selected_market.get("title", f"Market {selected_id}"))

best_bid = _book_quote(book, signal, "best_bid", "yes_bids")
best_ask = _book_quote(book, signal, "best_ask", "yes_asks")
spread_bps = _finite_decimal(signal.get("spread_bps"))
if spread_bps is None and best_bid is not None and best_ask is not None:
    mid = (best_bid + best_ask) / Decimal("2")
    if mid > 0:
        spread_bps = (best_ask - best_bid) / mid * Decimal("10000")
book_age_ms = _source_age_ms(book, signal)
market_alerts = [
    alert for alert in snapshot.get("alerts", [])
    if isinstance(alert, dict) and str(alert.get("market_id")) == selected_id
]
alert_kinds = {str(alert.get("kind", "")).lower() for alert in market_alerts}
if "stale" in alert_kinds or (
    book_age_ms is not None and book_age_ms > settings.max_staleness_ms
):
    data_status = "stale"
elif alert_kinds:
    data_status = "flagged: " + ", ".join(sorted(alert_kinds))
else:
    data_status = "fresh" if book_age_ms is not None else "unknown"

c1, c2, c3, c4 = st.columns(4)
c1.metric("Best bid", str(best_bid) if best_bid is not None else "—")
c2.metric("Best ask", str(best_ask) if best_ask is not None else "—")
c3.metric("Spread", f"{spread_bps:,.1f} bps" if spread_bps is not None else "—")
c4.metric("Quality score", signal.get("quality_score", "—"))

bids = book.get("yes_bids", [])
asks = book.get("yes_asks", [])
left, right = st.columns(2)
with left:
    st.subheader("Bid depth")
    st.dataframe([{"Price": price, "Shares": shares} for price, shares in bids], width="stretch", hide_index=True)
with right:
    st.subheader("Ask depth")
    st.dataframe([{"Price": price, "Shares": shares} for price, shares in asks], width="stretch", hide_index=True)

age_display = f"{book_age_ms:,} ms" if book_age_ms is not None else "unknown"
reason_text = ", ".join(signal.get("reasons", [])) or "—"
alert_text = ", ".join(sorted(alert_kinds)) or "—"
st.caption(
    f"Source update: {book.get('timestamp_ms', '—')} · Age: {age_display} · "
    f"Data status: {data_status} · Quality reasons: {reason_text} · Alerts: {alert_text}"
)
