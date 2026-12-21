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
f4, f5 = st.columns([2, 1])
search_text = f4.text_input("Search markets", placeholder="Title or market ID").strip().lower()
min_score = f5.slider("Minimum quality score", 0, 100, 0, step=5)

filtered = list(signals)
if search_text:
    filtered = [
        signal for signal in filtered
        if search_text in str(signal.get("title", "")).lower()
        or search_text == str(signal.get("market_id", "")).lower()
    ]
if min_score:
    filtered = [signal for signal in filtered if _decimal(signal.get("quality_score")) >= min_score]
if tier_filter != "All":
    filtered = [signal for signal in filtered if signal.get("quality_tier") == tier_filter]
if asset_filter != "All":
    filtered = [signal for signal in filtered if signal.get("underlying") == asset_filter]
if criteria_filter == "Meets criteria":
    filtered = [signal for signal in filtered if signal.get("meets_quality_criteria") is True]
elif criteria_filter == "Below criteria":
    filtered = [signal for signal in filtered if signal.get("meets_quality_criteria") is False]
filtered.sort(key=lambda signal: (-_decimal(signal.get("quality_score")), _decimal(signal.get("spread_bps")), -_decimal(signal.get("balanced_depth_usd"))))

def _csv_cell(value) -> str:
    text = str(value if value is not None else "")
    # Guard against spreadsheet formula injection from venue-supplied titles.
    if text[:1] in ("=", "+", "-", "@"):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'


def _signals_csv(rows) -> str:
    columns = ["market_id", "underlying", "title", "quality_score", "quality_tier", "best_bid",
               "best_ask", "spread_bps", "bid_depth_usd", "ask_depth_usd", "book_age_ms",
               "meets_quality_criteria"]
    lines = [",".join(columns)]
    lines += [",".join(_csv_cell(row.get(column)) for column in columns) for row in rows]
    return "\n".join(lines) + "\n"


if filtered:
    st.caption(f"{len(filtered)} of {len(signals)} markets shown")
    st.dataframe(
        [
            {
                "Asset": signal.get("underlying", "—"),
                "Market": signal.get("title", signal.get("market_id", "—")),
                "ID": signal.get("market_id", "—"),
                "Quality score": float(_decimal(signal.get("quality_score"))),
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
        column_config={
            "Quality score": st.column_config.ProgressColumn(
                "Quality score", min_value=0, max_value=100, format="%.1f",
                help="0–100: spread 40, two-sided depth 35, freshness 25.",
            ),
        },
    )
    st.download_button(
        "Download filtered signals (CSV)",
        _signals_csv(filtered),
        file_name="northline_quality_signals.csv",
        mime="text/csv",
        icon=":material/download:",
    )
    selected = st.selectbox(
        "Inspect market",
        filtered,
        format_func=lambda signal: f"{signal.get('underlying', '?')} · {signal.get('title', signal.get('market_id'))} · score {signal.get('quality_score')}",
    )
    parts = selected.get("score_components") if isinstance(selected.get("score_components"), dict) else {}
    if parts:
        p1, p2, p3 = st.columns(3)
        p1.metric("Spread points", f"{_decimal(parts.get('spread_points')):.1f} / 40")
        p2.metric("Depth points", f"{_decimal(parts.get('depth_points')):.1f} / 35")
        p3.metric("Freshness points", f"{_decimal(parts.get('freshness_points')):.1f} / 25")
    if selected.get("criteria_failures"):
        st.caption("Below criteria: " + ", ".join(selected["criteria_failures"]))
    with st.expander("Raw signal"):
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
