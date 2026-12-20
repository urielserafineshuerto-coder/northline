"""Market Opportunity Hunter — ranked market-quality signals, no trade advice."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

import streamlit as st

from northline.config import load_settings

settings = load_settings()
snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
signals = [item for item in snapshot.get("signals", []) if isinstance(item, dict)]
history = [item for item in snapshot.get("signal_history", []) if isinstance(item, dict)]


def _decimal(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else Decimal("0")
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


st.title("Market Opportunities Hunter", anchor=False)
st.caption("Ranks market conditions by quote quality. It does not estimate fair value or recommend a side.")
st.caption(
    "Configurable screen: spread ≤ "
    f"{settings.max_spread}, thinner-side visible depth ≥ ${settings.min_balanced_depth_usd}, "
    f"and book age ≤ {settings.max_staleness_ms:g} ms. Stale books are excluded and alerted. "
    "These are descriptive starting thresholds, not profitability standards."
)

f1, f2, f3 = st.columns(3)
tier_filter = f1.selectbox("Quality tier", ["All", "high_quality", "watch", "low_quality"])
assets = sorted({str(signal.get("underlying", "")) for signal in signals if signal.get("underlying")})
asset_filter = f2.selectbox("Asset", ["All", *assets])
criteria_filter = f3.selectbox("Market-quality criteria", ["All", "Meets criteria", "Below criteria"])

filtered = signals
if tier_filter != "All":
    filtered = [signal for signal in filtered if signal.get("quality_tier") == tier_filter]
if asset_filter != "All":
    filtered = [signal for signal in filtered if signal.get("underlying") == asset_filter]
if criteria_filter == "Meets criteria":
    filtered = [signal for signal in filtered if signal.get("meets_quality_criteria") is True]
elif criteria_filter == "Below criteria":
    filtered = [signal for signal in filtered if signal.get("meets_quality_criteria") is False]
filtered.sort(key=lambda signal: (-_decimal(signal.get("quality_score")), _decimal(signal.get("spread_bps")), -_decimal(signal.get("balanced_depth_usd"))))

if filtered:
    st.dataframe(
        [
            {
                "Asset": signal.get("underlying", "—"),
                "Market": signal.get("title", signal.get("market_id", "—")),
                "ID": signal.get("market_id", "—"),
                "Quality score": signal.get("quality_score", "—"),
                "Tier": signal.get("quality_tier", "—"),
                "Criteria": (
                    "Meets market-quality criteria"
                    if signal.get("meets_quality_criteria") is True
                    else "Below market-quality criteria"
                    if signal.get("meets_quality_criteria") is False
                    else "Not evaluated"
                ),
                "Criteria failures": ", ".join(signal.get("criteria_failures", [])),
                "Best bid": signal.get("best_bid", "—"),
                "Best ask": signal.get("best_ask", "—"),
                "Spread (bps)": signal.get("spread_bps", "—"),
                "Bid depth ($)": signal.get("bid_depth_usd", "—"),
                "Ask depth ($)": signal.get("ask_depth_usd", "—"),
                "Freshness (ms)": signal.get("book_age_ms", "—"),
                "Reasons": ", ".join(signal.get("reasons", [])),
            }
            for signal in filtered
        ],
        width="stretch",
        hide_index=True,
    )
    selected = st.selectbox(
        "Inspect market",
        filtered,
        format_func=lambda signal: f"{signal.get('underlying', '?')} · {signal.get('title', signal.get('market_id'))} · score {signal.get('quality_score')}",
    )
    st.json(selected)
else:
    st.info("No markets match these filters in the current snapshot.", icon=":material/search:")

with st.expander("Recently observed quality signals"):
    if history:
        st.dataframe(
            [
                {
                    "State": item.get("scan_state", "previous scan"),
                    "Last seen (UTC)": item.get("last_seen_at_utc", "—"),
                    "Asset": item.get("underlying", "—"),
                    "Market": item.get("title", item.get("market_id", "—")),
                    "Score": item.get("quality_score", "—"),
                    "Tier": item.get("quality_tier", "—"),
                    "Spread (bps)": item.get("spread_bps", "—"),
                }
                for item in history
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.caption("No earlier quality signals are cached in this session.")

st.warning("A quality score or meeting these configurable screening criteria describes the observed book only. It is not a forecast, a sure outcome, or evidence of profitability.", icon=":material/info:")
