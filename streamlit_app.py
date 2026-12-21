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
        value = sanitize_api_key(st.secrets.get("PREDICT_FUN_API_KEY"))
        if value:
            return value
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


def _clear_session_key() -> None:
    """Clear the editable key and close any feed authenticated with it."""
    st.session_state["session_read_only_key"] = ""
    st.session_state["session_read_only_key_input"] = ""
    _close_feed()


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


def _go_live() -> None:
    """Switch networks only after an explicit user action."""
    st.session_state["data_source"] = "Live read-only"
    st.session_state["network"] = "Mainnet"


def _key_hint(summary: dict[str, Any], network: str, has_key: bool) -> str:
    """Return a plain-language next step without exposing credential material."""
    error = str(summary.get("error", ""))
    if "requires " in error and "no request was made" in error:
        return "Mainnet needs a read-only API key. Enter it in the sidebar field, then press Enter to apply it."
    if any(code.casefold() in error.casefold() for code in ("401", "403", "Unauthorized", "Forbidden")):
        return (
            "The API rejected the request. Check that the key is active and that the selected network "
            "matches the network where the key was issued."
        )
    if network == "Testnet" and has_key:
        return "A key is set. Check that the selected network matches the network where the key was issued."
    return ""


if _auth_configured() and not _is_logged_in():
    st.title("Northline Market Hunter")
    st.info("Sign in with the configured identity provider to continue.", icon=":material/lock:")
    if st.button("Log in", type="primary"):
        st.login()
    st.stop()

with st.sidebar:
    st.header("Market Hunter")
    configured_key = _configured_secret_api_key()
    # Keep all automatic startup behavior offline, even when a deployment key exists.
    st.session_state.setdefault("data_source", "Replay")
    st.session_state.setdefault("network", "Testnet")
    mode = st.radio("Data source", ["Replay", "Live read-only"], key="data_source")
    network = st.radio("Predict.fun network", ["Mainnet", "Testnet"], key="network")
    rest_url = TESTNET_REST_URL if network == "Testnet" else DEFAULT_REST_URL
    st.caption(f"REST endpoint: `{rest_url}`")
    if "session_read_only_key_input" not in st.session_state:
        st.session_state["session_read_only_key_input"] = sanitize_api_key(
            st.session_state.get("session_read_only_key", "")
        )
    session_key = sanitize_api_key(st.text_input(
        "Read-only API key",
        key="session_read_only_key_input",
        type="password",
        help=(
            "Session-only; overrides an environment/deployment key while entered. "
            "Never used for signing or order placement."
        ),
    ))
    st.session_state["session_read_only_key"] = session_key
    api_key = session_key or configured_key
    if api_key:
        origin = "session" if session_key else "deployment"
        st.caption(f"Read-only key set ({origin}). Press Enter after pasting to apply it.")
    else:
        st.caption("No key set. Mainnet requires a read-only key; Testnet may allow public read-only access.")
    if api_key and mode == "Replay":
        st.info("A key is set, but Replay is selected, so no live data is fetched.", icon=":material/info:")
        st.button("Switch to live Mainnet", on_click=_go_live, type="primary")
    if configured_key:
        st.caption("A session key overrides the configured key; clearing it returns to the configured key.")
    if st.button("Refresh snapshot", icon=":material/refresh:"):
        feed = st.session_state.get("market_hunter_feed")
        if feed is not None:
            feed.invalidate()
        st.rerun()
    st.button("Clear session key", on_click=_clear_session_key)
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
    st.warning(summary["error"], icon=":material:wifi_off:")
    hint = _key_hint(summary, network, bool(api_key))
    if hint:
        st.info(hint, icon=":material/key:")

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
