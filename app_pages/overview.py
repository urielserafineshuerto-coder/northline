"""Market-quality overview for the read-only hunter."""

from __future__ import annotations

from collections import Counter

import streamlit as st

snapshot = st.session_state.get("northline_snapshot", {})
if not isinstance(snapshot, dict):
    snapshot = {}
summary = snapshot.get("summary", {}) if isinstance(snapshot.get("summary"), dict) else {}
search = summary.get("search", {}) if isinstance(summary.get("search"), dict) else {}
signals = [item for item in snapshot.get("signals", []) if isinstance(item, dict)]
markets = [item for item in snapshot.get("markets", []) if isinstance(item, dict)]
alerts = [item for item in snapshot.get("alerts", []) if isinstance(item, dict)]

st.caption("Non-directional market-quality ranking based on visible spread, two-sided depth, and book freshness.")

high_quality = sum(signal.get("quality_tier") == "high_quality" for signal in signals)
watch = sum(signal.get("quality_tier") == "watch" for signal in signals)
coverage = search.get("coverage_ratio", 1 if signals else 0)

k1, k2, k3, k4 = st.columns(4)
k1.metric("Markets scanned", summary.get("markets_scanned", len(markets)))
k2.metric("Quality signals", len(signals))
k3.metric("High-quality books", high_quality)
k4.metric("Scan coverage", f"{float(coverage) * 100:.1f}%")

if search.get("universe_truncated") or search.get("coverage_complete") is False:
    st.warning("Coverage is incomplete. Some listed markets or books were not included in this scan.", icon=":material/warning:")

left, right = st.columns([1.4, 1], gap="large")
with left:
    st.subheader("Top market-quality signals")
    if signals:
        st.dataframe(
            [
                {
                    "Rank": index + 1,
                    "Asset": signal.get("underlying", "—"),
                    "Market": signal.get("title", signal.get("market_id", "—")),
                    "Quality": signal.get("quality_score", "—"),
                    "Tier": signal.get("quality_tier", "—"),
                    "Spread (bps)": signal.get("spread_bps", "—"),
                    "Balanced depth ($)": signal.get("balanced_depth_usd", "—"),
                    "Book age (ms)": signal.get("book_age_ms", "—"),
                }
                for index, signal in enumerate(signals[:12])
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No fresh, valid market books produced a quality signal in this snapshot.", icon=":material/search:")

with right:
    st.subheader("Signal mix")
    tiers = Counter(str(signal.get("quality_tier", "unknown")) for signal in signals)
    if signals:
        st.bar_chart(
            [{"Tier": tier, "Markets": tiers[tier]} for tier in ("high_quality", "watch", "low_quality")],
            x="Tier",
            y="Markets",
            height=240,
        )
    st.metric("Watch tier", watch)
    st.metric("Integrity / data alerts", len(alerts))
    st.caption(f"Source: {summary.get('feed_status', 'Replay')} · Updated: {summary.get('fetched_at_utc', '—')}")

with st.expander(f"Data-quality alerts ({len(alerts)})", expanded=False):
    if alerts:
        st.dataframe(
            [
                {
                    "Market ID": alert.get("market_id", "—"),
                    "Kind": alert.get("kind", "—"),
                    "Detail": alert.get("detail", "—"),
                }
                for alert in alerts
            ],
            width="stretch",
            hide_index=True,
        )
        st.caption("Stale, crossed, malformed, and missing books are excluded from scoring and listed here.")
    else:
        st.caption("No integrity alerts in this snapshot.")

if summary.get("mode") == "Live Read-Only":
    st.subheader("Read-only feed health")
    health1, health2, health3, health4 = st.columns(4)
    health1.metric("Snapshot fetch", f"{summary.get('fetch_elapsed_ms', '—')} ms")
    health2.metric("API requests", summary.get("api_requests", "—"))
    health3.metric("Retries", summary.get("api_retries", "—"))
    health4.metric("Last request", f"{summary.get('last_request_latency_ms', '—')} ms")
    st.caption("Transport diagnostics help identify slow or retrying market-data reads; they are not market signals.")

st.info("Quality is descriptive, not predictive. No buy/sell direction, fair-value estimate, trade, or profit claim is produced.", icon=":material/info:")
