"""Northline overview — scan health, opportunities, and paper performance."""

from __future__ import annotations

from collections import Counter

import streamlit as st

from northline.ui import format_usd, float_or_zero, market_category

snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
summary = snapshot.get("summary", {}) if isinstance(snapshot.get("summary"), dict) else {}
search = summary.get("search", {}) if isinstance(summary.get("search"), dict) else {}
trades = snapshot.get("trades", []) if isinstance(snapshot.get("trades"), list) else []
opps = snapshot.get("opportunities", []) if isinstance(snapshot.get("opportunities"), list) else []
risk = snapshot.get("risk", {}) if isinstance(snapshot.get("risk"), dict) else {}
markets = [m for m in snapshot.get("markets", []) if isinstance(m, dict)]
category_filter = st.session_state.get("market_category_filter", "All") or "All"
category_by_id = {str(m.get("market_id")): market_category(m) for m in markets}
if category_filter != "All":
    opps = [o for o in opps if isinstance(o, dict) and o.get("market_ids") and all(category_by_id.get(str(mid)) == category_filter for mid in o.get("market_ids", []))]
    trades = [t for t in trades if isinstance(t, dict) and category_by_id.get(str(t.get("market_id"))) == category_filter]
    markets = [m for m in markets if market_category(m) == category_filter]

verified = [o for o in opps if isinstance(o, dict) and o.get("verified")]
verified_count = len(verified)
paper_pnl = sum((float_or_zero(t.get("pnl")) for t in trades if isinstance(t, dict)), 0.0)
bankroll = float_or_zero(st.session_state.get("paper_bankroll", 300))
exposure = float_or_zero(risk.get("exposure"))
market_count = (
    search.get("eligible_markets", len(markets))
    if category_filter == "All"
    else len(markets)
)

st.title("Market overview", anchor=False)
st.caption(f"{category_filter} category · Predict.fun only · paper-only scanner · structured asset metadata required")

if summary.get("error"):
    st.warning(summary["error"], icon=":material/wifi_off:")

k1, k2, k3, k4 = st.columns(4)
k1.metric("Eligible markets", market_count, help="Active markets with explicit structured asset metadata")
k2.metric("Verified opportunities", verified_count, help="Candidates that pass settlement proof and risk buffers")
k3.metric("Paper net P&L", format_usd(paper_pnl, signed=True), delta=f"{paper_pnl / bankroll * 100:.2f}% of bankroll" if bankroll else None)
k4.metric("Paper exposure", format_usd(exposure), delta=f"of {format_usd(bankroll)} bankroll")

mode = summary.get("mode", "Deterministic")
feed_status = summary.get("ws_status", "—")
updated_at = summary.get("fetched_at_utc", "—")
scan_count = search.get("markets_scanned", summary.get("ws_ticks", 0))
with st.container(border=True):
    s1, s2, s3, s4 = st.columns([1, 1, 1, 2])
    s1.markdown("**MODE**")
    s1.write(mode)
    s2.markdown("**FEED**")
    s2.write(feed_status)
    s3.markdown("**BOOKS SCANNED**")
    s3.write(scan_count)
    s4.markdown("**LAST UPDATE**")
    s4.write(updated_at)

left, right = st.columns([1.1, 1], gap="large")
with left:
    with st.container(border=True):
        st.subheader("Opportunity mix")
        counts = Counter(str(o.get("strategy", "?")) for o in verified if isinstance(o, dict))
        chart_rows = [{"Strategy": key, "Verified": counts.get(key, 0)} for key in ("A", "B", "C", "D", "E")]
        if verified:
            st.bar_chart(chart_rows, x="Strategy", y="Verified", color="#71e2be", height=240)
        else:
            st.info("No verified candidates in this snapshot. The scanner will show them here after a proof passes.", icon=":material/search:")
    with st.container(border=True):
        st.subheader("Latest paper activity")
        if trades:
            st.dataframe(
                [
                    {
                        "Market": t.get("market_id", "—"),
                        "Strategy": t.get("strategy", "—"),
                        "Shares": t.get("quantity", "—"),
                        "P&L": format_usd(t.get("pnl"), signed=True),
                    }
                    for t in trades[-8:]
                    if isinstance(t, dict)
                ],
                width="stretch", hide_index=True,
            )
        else:
            st.caption("Paper activity appears here; no live orders are sent.")

with right:
    with st.container(border=True):
        st.subheader("Best verified opportunities")
        ranked = sorted(verified, key=lambda o: float_or_zero(o.get("guaranteed_profit")), reverse=True)
        if ranked:
            st.dataframe(
                [
                    {
                        "Strategy": o.get("strategy", "—"),
                        "Markets": " · ".join(map(str, o.get("market_ids", []))),
                        "Guaranteed profit": format_usd(o.get("guaranteed_profit"), signed=True),
                        "Net edge": o.get("net_edge_bps", "—"),
                        "Size": o.get("size_shares", "—"),
                    }
                    for o in ranked[:6]
                ],
                width="stretch", hide_index=True,
            )
        else:
            st.info("No opportunity has cleared all settlement and fee checks.", icon=":material/verified_user:")
    with st.container(border=True):
        st.subheader("Safety posture")
        if risk.get("kill_switch"):
            st.error("Paper risk kill switch is engaged.", icon=":material/gpp_bad:")
        else:
            st.success("Paper-only · structured assets · Predict.fun-only", icon=":material/shield:")
        st.caption("Every candidate is depth-aware and settlement-proved. No wallet, signing, or live order submission is present.")
