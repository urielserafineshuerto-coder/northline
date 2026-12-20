"""Read-only market and order-book quality explorer."""

from __future__ import annotations

import streamlit as st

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

ids = [str(market.get("market_id")) for market in markets if str(market.get("market_id")) in books]
if not ids:
    st.info("No order-book snapshots are available to inspect.")
    st.stop()
selected_id = st.selectbox("Order book", ids, format_func=lambda mid: f"{by_id.get(mid, {}).get('underlying', '?')} · {next((m.get('title', mid) for m in markets if str(m.get('market_id')) == mid), mid)}")
book = books[selected_id]
selected_market = next(market for market in markets if str(market.get("market_id")) == selected_id)
signal = by_id.get(selected_id, {})
st.subheader(selected_market.get("title", f"Market {selected_id}"))

c1, c2, c3, c4 = st.columns(4)
c1.metric("Best bid", signal.get("best_bid", "—"))
c2.metric("Best ask", signal.get("best_ask", "—"))
c3.metric("Spread", f"{signal.get('spread_bps', '—')} bps")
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

st.caption(f"Source update: {book.get('timestamp_ms', '—')} · Age: {signal.get('book_age_ms', '—')} ms · Quality reasons: {', '.join(signal.get('reasons', [])) or '—'}")
