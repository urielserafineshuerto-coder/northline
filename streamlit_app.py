"""Northline Market Hunter — read-only Predict.fun market-quality dashboard."""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st

from northline.adapters.predict_fun import sanitize_api_key
from northline.dashboard_data import run_dashboard_simulation
from northline.live_feed import MarketHunterFeed
from northline.ui import apply_global_styles

logger = logging.getLogger(__name__)
DEFAULT_REST_URL = "https://api.predict.fun"
TESTNET_REST_URL = "https://api-testnet.predict.fun"

st.set_page_config(
    page_title="Northline Market Hunter",
    page_icon=":material/travel_explore:",
    layout="wide",
)
apply_global_styles()


def _auth_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:
        return False


def _is_logged_in() -> bool:
    try:
        return bool(st.user.is_logged_in)
    except Exception:
        return False


def _configured_secret_api_key() -> str:
    try:
        value = st.secrets.get("PREDICT_FUN_API_KEY")
        if value:
            return sanitize_api_key(value)
    except Exception:
        pass
    return sanitize_api_key(os.environ.get("PREDICT_FUN_API_KEY", ""))


def _feed_fingerprint(api_key: str, rest_url: str) -> str:
    return hashlib.sha256(f"{api_key}|{rest_url}".encode()).hexdigest()[:16]


def _close_feed() -> None:
    feed = st.session_state.pop("market_hunter_feed", None)
    st.session_state.pop("market_hunter_feed_key", None)
    if feed is not None:
        try:
            feed.close()
        except Exception:
            logger.debug("Unable to close old read-only feed", exc_info=True)


def _get_live_feed(api_key: str, rest_url: str) -> MarketHunterFeed:
    fingerprint = _feed_fingerprint(api_key, rest_url)
    existing = st.session_state.get("market_hunter_feed")
    if existing is not None and st.session_state.get("market_hunter_feed_key") == fingerprint:
        return existing
    _close_feed()
    feed = MarketHunterFeed(api_key=api_key, rest_base_url=rest_url, ttl_s=5.0)
    st.session_state["market_hunter_feed"] = feed
    st.session_state["market_hunter_feed_key"] = fingerprint
    return feed


if _auth_configured() and not _is_logged_in():
    st.title("Northline Market Hunter")
    st.info("Sign in with the configured identity provider to continue.", icon=":material/lock:")
    if st.button("Log in", type="primary"):
        st.login()
    st.stop()

with st.sidebar:
    st.header("Market Hunter")
    mode = st.radio("Data source", ["Replay", "Live read-only"], index=0)
    network = st.radio("Predict.fun network", ["Mainnet", "Testnet"], index=1)
    rest_url = TESTNET_REST_URL if network == "Testnet" else DEFAULT_REST_URL
    st.caption(f"REST endpoint: `{rest_url}`")
    configured_key = _configured_secret_api_key()
    api_key = sanitize_api_key(st.text_input(
        "Read-only API key",
        value="" if configured_key else st.session_state.get("session_read_only_key", ""),
        type="password",
        help="Session-only. Never used for signing or order placement.",
        disabled=bool(configured_key),
    )) or configured_key
    if not configured_key:
        st.session_state["session_read_only_key"] = api_key
    if st.button("Refresh snapshot", icon=":material/refresh:"):
        feed = st.session_state.get("market_hunter_feed")
        if feed is not None:
            feed.invalidate()
        st.rerun()
    if st.button("Clear session key"):
        st.session_state["session_read_only_key"] = ""
        _close_feed()
        st.rerun()
    st.caption("Read-only market data. No orders, fills, or directional recommendations.")

if mode == "Live read-only":
    feed = _get_live_feed(api_key, rest_url)
    try:
        snapshot = feed.get_latest_snapshot()
    except Exception as exc:
        logger.exception("Market hunter feed failed")
        snapshot = {
            "summary": {
                "error": f"Market feed failed: {exc}",
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                "mode": "Live Read-Only",
                "read_only": True,
            },
            "markets": [],
            "signals": [],
            "books": {},
            "alerts": [],
        }
else:
    snapshot = run_dashboard_simulation(sim_mode="Deterministic")

st.session_state["northline_snapshot"] = snapshot
summary = snapshot.get("summary", {}) if isinstance(snapshot, dict) else {}
if isinstance(summary, dict) and summary.get("error"):
    st.warning(summary["error"], icon=":material/wifi_off:")

pages = [
    st.Page("app_pages/overview.py", title="Overview", icon=":material/dashboard:"),
    st.Page("app_pages/opportunities.py", title="Market Opportunities", icon=":material/travel_explore:"),
    st.Page("app_pages/markets.py", title="Markets", icon=":material/storefront:"),
]
page = st.navigation(pages, position="top")
with st.container(horizontal=True, vertical_alignment="center"):
    st.title(page.title, icon=page.icon, anchor=False)
    st.caption(
        f"{summary.get('mode', 'Replay')} · {summary.get('markets_scanned', 0)} markets scanned · "
        f"{summary.get('quality_signals', 0)} quality signals · read-only"
    )
page.run()
