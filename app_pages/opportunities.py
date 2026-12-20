"""Opportunity desk — filter, compare, and inspect paper-only candidates."""

from __future__ import annotations

import streamlit as st

from northline.ui import decimal_or_zero, format_usd, float_or_zero, market_category

snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
all_opps = [o for o in snapshot.get("opportunities", []) if isinstance(o, dict)]
trades = [t for t in snapshot.get("trades", []) if isinstance(t, dict)]
opportunity_history = [o for o in snapshot.get("opportunity_history", []) if isinstance(o, dict)]
markets = [m for m in snapshot.get("markets", []) if isinstance(m, dict)]
category_filter = st.session_state.get("market_category_filter", "All") or "All"
category_by_id = {str(m.get("market_id")): market_category(m) for m in markets}
if category_filter != "All":
    all_opps = [
        o for o in all_opps
        if o.get("market_ids") and all(category_by_id.get(str(mid)) == category_filter for mid in o.get("market_ids", []))
    ]
    opportunity_history = [
        o for o in opportunity_history
        if (
            all(market_category({"category_slug": slug}) == category_filter for slug in o.get("market_categories", []))
            if o.get("market_categories")
            else o.get("market_ids") and all(category_by_id.get(str(mid)) == category_filter for mid in o.get("market_ids", []))
        )
    ]
    trades = [
        t for t in trades
        if category_by_id.get(str(t.get("market_id"))) == category_filter
    ]
summary = snapshot.get("summary", {}) if isinstance(snapshot.get("summary"), dict) else {}
search = summary.get("search", {}) if isinstance(summary.get("search"), dict) else {}
verified_all = [o for o in all_opps if o.get("verified")]
best_profit = max((float_or_zero(o.get("guaranteed_profit")) for o in verified_all), default=0.0)

st.title("Opportunity desk", anchor=False)
st.caption(
    "Only mathematically verified, 100%-confidence opportunities are shown: worst-case profit must remain positive after fees, slippage and safety buffers, meet the configured dollar floor, and deliver at least 1% net ROI (100 bps). This is analysis only; no orders are submitted."
)

if search:
    st.caption(
        f"Automated search · {search.get('markets_scanned', 0)} books scanned · "
        f"{search.get('eligible_markets', 0)} eligible structured-asset markets · "
        f"rotation {search.get('scan_offset', 0)} → {search.get('next_scan_offset', 0)}"
    )

m1, m2, m3, m4 = st.columns(4)
m1.metric("1%+ sure-profit opportunities", len(all_opps))
m2.metric("100% confidence", len(verified_all))
m3.metric("Best worst-case profit", format_usd(best_profit, signed=True))
m4.metric("Paper fills", len(trades))

with st.container(border=True):
    f1, f2 = st.columns([1, 1.2])
    strategies = sorted({str(o.get("strategy", "?")) for o in all_opps})
    strategy_filter = f1.selectbox("Strategy", ["All strategies", *strategies], key="opp_strategy_filter")
    minimum_roi = max(100, int(summary.get("min_net_edge_bps", 100)))
    min_edge = f2.number_input(
        "Minimum net ROI (bps)", min_value=100, value=minimum_roi, step=25, key="opp_min_edge"
    )

filtered = all_opps
if strategy_filter != "All strategies":
    filtered = [o for o in filtered if str(o.get("strategy", "?")) == strategy_filter]
filtered = [o for o in filtered if decimal_or_zero(o.get("net_edge_bps")) >= decimal_or_zero(min_edge)]
filtered.sort(key=lambda o: (not bool(o.get("verified")), -float_or_zero(o.get("guaranteed_profit"))))

left, right = st.columns([1.35, 1], gap="large")
with left:
    with st.container(border=True):
        st.subheader(f"Ranked candidates · {len(filtered)}")
        if filtered:
            st.dataframe(
                [
                    {
                        "Proof": "VERIFIED" if o.get("verified") else "REVIEW",
                        "Strategy": o.get("strategy", "—"),
                        "Market IDs": " · ".join(map(str, o.get("market_ids", []))),
                        "Guaranteed P&L": format_usd(o.get("guaranteed_profit"), signed=True),
                        "Net edge": f"{float_or_zero(o.get('net_edge_bps')):,.1f} bps",
                        "Size": o.get("size_shares", "—"),
                    }
                    for o in filtered
                ],
                width="stretch", hide_index=True,
            )
        elif all_opps:
            st.info("No candidates match the selected filters.", icon=":material/filter_alt_off:")
        else:
            st.info("No candidates in this snapshot. Use Live Read-Only with an authorized key to scan Predict.fun, or view the deterministic replay.", icon=":material/search:")

with right:
    with st.container(border=True):
        st.subheader("Candidate inspection")
        if filtered:
            selected = st.selectbox(
                "Select candidate",
                range(len(filtered)),
                format_func=lambda idx: (
                    f"{filtered[idx].get('strategy', '?')} · "
                    f"{format_usd(filtered[idx].get('guaranteed_profit'), signed=True)} · "
                    f"{'verified' if filtered[idx].get('verified') else 'unverified'}"
                ),
                key="opp_inspector_select",
            )
            opportunity = filtered[selected]
            st.metric("Worst-case profit", format_usd(opportunity.get("guaranteed_profit"), signed=True))
            st.caption(
                f"Settlement confidence: {opportunity.get('settlement_confidence', '—')} · "
                f"Status: {opportunity.get('status', '—')} · "
                f"Markets: {', '.join(map(str, opportunity.get('market_ids', [])))}"
            )
            with st.expander("Leg-by-leg details", expanded=True):
                legs = opportunity.get("legs", [])
                if legs:
                    st.dataframe(legs, width="stretch", hide_index=True)
                else:
                    st.caption("No leg details supplied.")
                st.json({k: v for k, v in opportunity.items() if k != "legs"})
        else:
            st.caption("Select a candidate from the filtered list to inspect proof and legs.")

with st.container(border=True):
    st.subheader("Paper execution history")
    if trades:
        st.dataframe(trades, width="stretch", hide_index=True)
    else:
        st.caption("No paper fills have been recorded for this snapshot. Live order submission is disabled.")

with st.container(border=True):
    st.subheader("Recently discovered across scan rotations")
    st.caption("Historical candidates are retained for one hour. ‘Previous scan’ entries are not current quotes; re-scan and revalidate before relying on them.")
    if opportunity_history:
        st.dataframe(
            [
                {
                    "Scan": o.get("scan_state", "previous scan"),
                    "Last seen (UTC)": o.get("last_seen_at_utc", "—"),
                    "Strategy": o.get("strategy", "—"),
                    "Markets": " · ".join(map(str, o.get("market_ids", []))),
                    "Last guaranteed profit": format_usd(o.get("guaranteed_profit"), signed=True),
                    "Last edge": f"{float_or_zero(o.get('net_edge_bps')):,.1f} bps",
                }
                for o in opportunity_history
            ],
            width="stretch", hide_index=True,
        )
    else:
        st.caption("No candidates have been observed in earlier live scan cycles.")
