"""Risk cockpit — exposure headroom, paper caps, and kill-switch state."""

from __future__ import annotations

import streamlit as st

from northline.config import load_settings
from northline.ui import decimal_or_zero, format_usd, float_or_zero

snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
risk = snapshot.get("risk", {}) if isinstance(snapshot.get("risk"), dict) else {}
summary = snapshot.get("summary", {}) if isinstance(snapshot.get("summary"), dict) else {}
trades = [t for t in snapshot.get("trades", []) if isinstance(t, dict)]
settings = load_settings()

bankroll = decimal_or_zero(st.session_state.get("paper_bankroll", settings.total_paper_capital_usd))
exposure = decimal_or_zero(risk.get("exposure", 0))
kill = bool(risk.get("kill_switch", False))
pnl = sum((decimal_or_zero(t.get("pnl")) for t in trades), decimal_or_zero(0))
headroom = max(decimal_or_zero(0), bankroll - exposure)

st.title("Risk cockpit", anchor=False)
st.caption("Paper portfolio limits and circuit-breaker status")

if kill:
    st.error("KILL SWITCH ENGAGED · new paper exposure must remain blocked", icon=":material/gpp_bad:")
else:
    st.success("Risk controls armed · no live execution pathway", icon=":material/shield:")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Paper bankroll", format_usd(bankroll))
c2.metric("Current exposure", format_usd(exposure), delta=f"{(exposure / bankroll * 100):.1f}% used" if bankroll else None)
c3.metric("Available headroom", format_usd(headroom))
c4.metric("Snapshot P&L", format_usd(pnl, signed=True))

with st.container(border=True):
    st.subheader("Exposure utilization")
    ratio = min(1.0, max(0.0, float(exposure / bankroll))) if bankroll else 0.0
    st.progress(ratio, text=f"{ratio * 100:.1f}% of displayed bankroll")
    st.caption("Progress is descriptive; independent per-opportunity, per-market, and concurrent caps remain enforced by the engine.")

caps = [
    ("Per opportunity", settings.max_capital_per_opportunity_usd),
    ("Per market", settings.max_capital_per_market_usd),
    ("Concurrent exposure", settings.max_concurrent_exposure_usd),
    ("Unhedged exposure", settings.max_unhedged_exposure_usd),
    ("Daily loss limit", settings.daily_loss_limit_usd),
    ("Maximum drawdown", f"{settings.max_drawdown_pct * 100:.1f}%"),
]
with st.container(border=True):
    st.subheader("Configured limits")
    cols = st.columns(3)
    for idx, (label, value) in enumerate(caps):
        with cols[idx % 3]:
            st.markdown(f"**{label}**")
            st.write(format_usd(value) if not isinstance(value, str) else value)

with st.container(border=True):
    st.subheader("Exposure by market")
    per_market: dict[str, float] = {}
    for trade in trades:
        mid = str(trade.get("market_id", "?"))
        per_market[mid] = per_market.get(mid, 0.0) + float_or_zero(trade.get("gross_cost"))
    if per_market:
        rows = [{"Market ID": mid, "Paper cost": format_usd(amount)} for mid, amount in sorted(per_market.items())]
        st.dataframe(rows, width="stretch", hide_index=True)
        st.bar_chart(
            [{"Market": mid, "Exposure USD": amount} for mid, amount in per_market.items()],
            x="Market", y="Exposure USD", color="#63c7e8", height=240,
        )
    else:
        st.caption("No paper exposure is currently recorded.")
