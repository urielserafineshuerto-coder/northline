"""Market monitor — category filters, live price heartbeat, and book depth."""

from __future__ import annotations

from collections import defaultdict

import streamlit as st

from northline.ui import float_or_zero, market_category

snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
markets = [m for m in snapshot.get("markets", []) if isinstance(m, dict)]
books = snapshot.get("books", {}) if isinstance(snapshot.get("books"), dict) else {}
alerts = [a for a in snapshot.get("alerts", []) if isinstance(a, dict)]
summary = snapshot.get("summary", {}) if isinstance(snapshot.get("summary"), dict) else {}
search = summary.get("search", {}) if isinstance(summary.get("search"), dict) else {}
history = [p for p in snapshot.get("price_history", []) if isinstance(p, dict)]
category_filter = st.session_state.get("market_category_filter", "All") or "All"
market_by_id = {str(m.get("market_id")): m for m in markets}
visible_markets = [m for m in markets if category_filter == "All" or market_category(m) == category_filter]
visible_ids = {str(m.get("market_id")) for m in visible_markets}
visible_books = {mid: book for mid, book in books.items() if category_filter == "All" or str(mid) in visible_ids}

st.title("Market monitor", anchor=False)
st.caption(f"Category: {category_filter} · Structured category labels only · strategy scope remains BNB-only")

if summary.get("error"):
    st.error(str(summary["error"]), icon=":material/wifi_off:")

if search:
    listed_count = int(search.get("markets_listed", 0) or 0)
    eligible_count = int(search.get("eligible_bnb_markets", 0) or 0)
    if listed_count > 0 and eligible_count == 0:
        counts = search.get("structured_underlying_counts", {})
        if isinstance(counts, dict) and counts:
            most_common = sorted(counts.items(), key=lambda item: (-int(item[1]), str(item[0])))[:6]
            breakdown = ", ".join(f"{asset}: {count}" for asset, count in most_common)
        else:
            breakdown = "no structured asset symbols were recognized"
        st.warning(
            f"Received {listed_count} market listings, but none matched the BNB-only filter, "
            f"so no orderbooks were requested. Structured asset metadata: {breakdown}. "
            "Titles are intentionally not used to guess the asset. If BNB markets are expected, "
            "this metadata summary helps identify an API-schema mismatch.",
            icon=":material/troubleshoot:",
        )
    a, b, c, d = st.columns(4)
    a.metric("Markets listed", search.get("markets_listed", 0))
    b.metric("Eligible BNB", search.get("eligible_bnb_markets", 0))
    c.metric("Books scanned", search.get("markets_scanned", 0))
    d.metric("Next rotation", search.get("next_scan_offset", 0))
    total = max(1.0, float_or_zero(search.get("eligible_bnb_markets")))
    st.progress(min(1.0, float_or_zero(search.get("markets_scanned")) / total), text="This cycle’s book coverage (rotation across eligible BNB markets)")
    st.caption(
        f"Discovery {float_or_zero(search.get('discovery_elapsed_ms')):.0f} ms · "
        f"orderbook fetch + parse {float_or_zero(search.get('orderbooks_elapsed_ms')):.0f} ms · "
        f"feed end-to-end {float_or_zero(summary.get('fetch_elapsed_ms')):.0f} ms"
    )
    if search.get("universe_truncated"):
        st.warning("The configured market discovery cap was reached. This snapshot is a partial universe; increase the safe cap or use narrower structured API filters before claiming full coverage.")

universe_tab, heartbeat_tab, depth_tab, alert_tab = st.tabs(["Market universe", "Price heartbeat", "Orderbook depth", "Integrity alerts"])
with universe_tab:
    if visible_markets:
        query = st.text_input("Filter markets", placeholder="Search title or market ID", key="markets_search")
        filtered = [
            market for market in visible_markets
            if not query or query.casefold() in str(market.get("title", "")).casefold()
            or query.casefold() in str(market.get("market_id", "")).casefold()
        ]
        st.dataframe(
            [
                {
                    "Market ID": m.get("market_id", "—"),
                    "Market": m.get("title", "—"),
                    "Category": market_category(m),
                    "Underlying": m.get("underlying", "—"),
                    "Book loaded": "Yes" if str(m.get("market_id")) in books else "Pending / unavailable",
                }
                for m in filtered
            ],
            width="stretch", hide_index=True,
        )
    elif category_filter == "Sports":
        st.info("No sports markets are available in this BNB-only scanner. The category filter is shown for navigation, but the locked engine will not scan non-BNB markets.", icon=":material/sports:")
    else:
        st.info("No BNB markets in this snapshot. Live discovery requires structured BNB metadata; titles are intentionally not used as a fallback.", icon=":material/search_off:")

with heartbeat_tab:
    st.subheader("Current market prices")
    latest_by_market: dict[str, list[dict]] = defaultdict(list)
    for point in history:
        mid = str(point.get("market_id", ""))
        metadata = market_by_id.get(mid, point)
        if category_filter != "All" and market_category(metadata) != category_filter:
            continue
        latest_by_market[mid].append(point)
    if latest_by_market:
        card_cols = st.columns(min(4, len(latest_by_market)))
        latest_mids = sorted(latest_by_market, key=lambda value: (0, int(value)) if value.isdigit() else (1, value))
        for index, mid in enumerate(latest_mids[:8]):
            points = latest_by_market[mid]
            current = float_or_zero(points[-1].get("mid"))
            previous = float_or_zero(points[-2].get("mid")) if len(points) > 1 else None
            delta = f"{(current - previous) * 100:+.2f}¢" if previous is not None else None
            card_cols[index % len(card_cols)].metric(f"Market {mid} · midpoint", f"{current * 100:.2f}¢", delta=delta, delta_color="normal")

        selected_series = st.multiselect(
            "Markets on chart",
            latest_mids,
            default=latest_mids[: min(5, len(latest_mids))],
            format_func=lambda mid: str(market_by_id.get(mid, {}).get("title") or f"Market {mid}"),
            key="heartbeat_markets",
        )
        timestamps: dict[str, dict[str, float | None]] = {}
        for mid in selected_series:
            for point in latest_by_market[mid]:
                timestamp = str(point.get("timestamp_utc", ""))
                if not timestamp:
                    continue
                timestamps.setdefault(timestamp, {})[f"Market {mid}"] = float_or_zero(point.get("mid")) * 100
        chart_rows = [
            {"Time (UTC)": timestamp, **values}
            for timestamp, values in sorted(timestamps.items())
        ]
        if chart_rows and selected_series:
            st.line_chart(chart_rows, x="Time (UTC)", y=[f"Market {mid}" for mid in selected_series], height=340)
            st.caption("Midpoint in cents per share · one point per successful read-only scan. History is held in this browser session and capped per market.")
        else:
            st.info("Select at least one market to plot its heartbeat.", icon=":material/show_chart:")
    else:
        st.info("Live price history begins after the first successful Live Read-Only scan. Deterministic replay does not claim to be a live price feed.", icon=":material/monitor_heart:")

with depth_tab:
    if not visible_books:
        st.info("No orderbooks are loaded for this category in the current snapshot.", icon=":material/query_stats:")
    else:
        market_ids = sorted(visible_books.keys(), key=lambda item: (0, int(item)) if str(item).isdigit() else (1, str(item)))
        market_id = st.selectbox("Market book", market_ids, key="market_depth_selector")
        book = visible_books[market_id]
        market_info = market_by_id.get(str(market_id), {})
        st.markdown(f"#### {market_info.get('title', f'Market {market_id}')}")
        yes_bids, yes_asks = book.get("yes_bids", []), book.get("yes_asks", [])
        no_bids, no_asks = book.get("no_bids", []), book.get("no_asks", [])
        q1, q2, q3, q4 = st.columns(4)
        q1.metric("YES best bid", yes_bids[0][0] if yes_bids else "—")
        q2.metric("YES best ask", yes_asks[0][0] if yes_asks else "—")
        q3.metric("Spread", f"{float_or_zero(book.get('spread_bps')):,.1f} bps" if book.get("spread_bps") is not None else "—")
        q4.metric("Snapshot received (UTC ms)", book.get("received_at_ms", "—"))
        st.caption(f"Venue last book update (UTC ms): {book.get('timestamp_ms', 'unknown')}")
        chart_rows = []
        for side, levels in (("YES bid", yes_bids), ("YES ask", yes_asks), ("NO bid", no_bids), ("NO ask", no_asks)):
            for price, shares in levels:
                chart_rows.append({"Level": f"{side} · {price}", "Shares": float_or_zero(shares), "Side": side})
        if chart_rows:
            st.bar_chart(chart_rows, x="Level", y="Shares", color="Side", height=280)
        bid_col, ask_col = st.columns(2)
        with bid_col:
            st.markdown("**YES bids**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in yes_bids], width="stretch", hide_index=True)
            st.markdown("**NO bids · exact complement**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in no_bids], width="stretch", hide_index=True)
        with ask_col:
            st.markdown("**YES asks**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in yes_asks], width="stretch", hide_index=True)
            st.markdown("**NO asks · exact complement**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in no_asks], width="stretch", hide_index=True)

with alert_tab:
    if alerts:
        st.dataframe(alerts, width="stretch", hide_index=True)
    else:
        st.success("No integrity alerts in this snapshot.", icon=":material/verified:")
