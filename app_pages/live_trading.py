"""Read-only book explorer with a clearly separated paper-review control."""

from __future__ import annotations

import streamlit as st

from northline.ui import float_or_zero, market_category

snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
books = snapshot.get("books", {}) if isinstance(snapshot.get("books"), dict) else {}
summary = snapshot.get("summary", {}) if isinstance(snapshot.get("summary"), dict) else {}
markets = snapshot.get("markets", []) if isinstance(snapshot.get("markets"), list) else []

st.title("Orderbook explorer", anchor=False)
st.caption("Predict.fun data is read-only. This screen never submits, cancels, signs, or moves funds.")

status, updated = st.columns([1, 2])
status.metric("Feed status", summary.get("ws_status", "—"))
updated.metric("Last snapshot (UTC)", summary.get("fetched_at_utc", "—"))

if summary.get("mode") == "Live Dry Run":
    st.subheader("Live-data dry-run results")
    st.caption("Simulated against the current read-only scan; this is not an order, account fill, or persistent paper ledger entry. Each scan is an independent preview.")
    dry_run_trades = [trade for trade in snapshot.get("trades", []) if isinstance(trade, dict)]
    if dry_run_trades:
        st.dataframe(
            [
                {
                    "Mode": "DRY RUN — no order sent",
                    "Strategy": trade.get("strategy", "—"),
                    "Market IDs": " · ".join(map(str, trade.get("market_ids", []))),
                    "Shares (simulated)": trade.get("quantity", "—"),
                    "Paper cost": trade.get("gross_cost", "—"),
                    "Worst-case P&L": trade.get("guaranteed_profit", "—"),
                }
                for trade in dry_run_trades
            ],
            width="stretch", hide_index=True,
        )
    else:
        st.info("No risk-approved, verified 1%+ opportunities produced a paper fill in this scan.", icon=":material/science:")

category_filter = st.session_state.get("market_category_filter", "All") or "All"
market_lookup = {str(m.get("market_id")): m for m in markets if isinstance(m, dict)}
if category_filter != "All":
    books = {
        mid: book for mid, book in books.items()
        if market_category(market_lookup.get(str(mid), {})) == category_filter
    }

if not books:
    if category_filter == "Sports":
        st.info("Sports/event markets without an explicitly structured underlying asset are excluded from this asset scanner.", icon=":material/sports:")
    if summary.get("error"):
        st.warning(summary["error"], icon=":material/wifi_off:")
    st.info("No orderbooks are available. Choose Deterministic replay or select Live Read-Only / Live Dry Run. Mainnet requires a securely configured API key; Predict documents Testnet REST reads as keyless.", icon=":material/menu_book:")
    st.stop()

market_ids = sorted(books, key=lambda item: (0, int(item)) if str(item).isdigit() else (1, str(item)))
selected_id = st.selectbox("Market", market_ids, key="live_market")
book = books[selected_id]
market = next((m for m in markets if str(m.get("market_id")) == str(selected_id)), {})
if market.get("title"):
    st.markdown(f"### {market['title']}")

bids = book.get("yes_bids", [])
asks = book.get("yes_asks", [])
no_bids = book.get("no_bids", [])
no_asks = book.get("no_asks", [])
q1, q2, q3, q4 = st.columns(4)
q1.metric("YES bid", bids[0][0] if bids else "—", delta=f"{bids[0][1]} shares" if bids else None)
q2.metric("YES ask", asks[0][0] if asks else "—", delta=f"{asks[0][1]} shares" if asks else None)
q3.metric("YES spread", f"{float_or_zero(book.get('spread_bps')):,.1f} bps" if book.get("spread_bps") is not None else "—")
q4.metric("Scanned books", summary.get("ws_ticks", 0))

book_tab, scenario_tab = st.tabs(["Depth ladder", "Paper review"])
with book_tab:
    yes_col, no_col = st.columns(2, gap="large")
    with yes_col:
        with st.container(border=True):
            st.subheader("YES book")
            st.markdown("**Offers · asks**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in asks], width="stretch", hide_index=True)
            st.markdown("**Bids**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in bids], width="stretch", hide_index=True)
    with no_col:
        with st.container(border=True):
            st.subheader("NO book")
            st.caption("Derived from YES using exact complement; no independent NO feed is assumed.")
            st.markdown("**Offers · asks**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in no_asks], width="stretch", hide_index=True)
            st.markdown("**Bids**")
            st.dataframe([{"Price": p, "Shares": s} for p, s in no_bids], width="stretch", hide_index=True)
    chart_rows = []
    for side, levels in (("YES bids", bids), ("YES asks", asks), ("NO bids", no_bids), ("NO asks", no_asks)):
        for price, shares in levels:
            chart_rows.append({"Price level": f"{side} · {price}", "Shares": float_or_zero(shares), "Side": side})
    if chart_rows:
        with st.container(border=True):
            st.subheader("Visible depth")
            st.bar_chart(chart_rows, x="Price level", y="Shares", color="Side", height=280)

with scenario_tab:
    st.subheader("Paper review note")
    st.caption("This control records a review note only. It does not calculate a fill or send an order.")
    quantity = st.number_input("Shares to review", min_value=1, max_value=1000, value=10, step=1, key="paper_qty")
    if st.button("Add paper review note", key="paper_fill_btn", icon=":material/bookmark_add:"):
        notes = st.session_state.setdefault("manual_paper_fills", [])
        notes.append({"market_id": selected_id, "quantity": int(quantity), "note": "review only; no fill or order"})
        st.success(f"Review note added for market {selected_id} × {quantity} shares. No fill was simulated.")
    notes = [n for n in st.session_state.get("manual_paper_fills", []) if isinstance(n, dict)]
    if notes:
        st.dataframe(notes[-10:], width="stretch", hide_index=True)
