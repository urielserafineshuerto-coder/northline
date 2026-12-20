"""Northline 2.0 — Multipage Streamlit entrypoint (paper-only Predict.fun market monitor).

Safety locks (see AGENTS.md): structured assets only, predict.fun-only, paper-only.
This module is a thin UI shell — all pricing, fee, and risk math lives in
the ``northline`` engine package and must use ``Decimal`` internally.
The ``float`` bankroll value below is a display-widget boundary only.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import streamlit as st

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Resilient imports: the engine package may be absent (partial checkout).
# Fall back to stubs that surface a structured error snapshot instead of
# crashing the dashboard on import.
# ---------------------------------------------------------------------------
try:
    from northline.adapters.predict_fun import sanitize_api_key
    from northline.dashboard_data import STRATEGY_OPTIONS, run_dashboard_simulation
    from northline.live_feed import LiveArbitrageFeed
    from northline.ui import apply_global_styles
except ImportError as exc:  # pragma: no cover - exercised only on partial checkout
    logger.warning("northline engine package unavailable: %s", exc)

    def sanitize_api_key(value: Any) -> str:
        """Fallback key sanitizer: strip whitespace; accept None safely."""
        if not value:
            return ""
        return str(value).strip()

    STRATEGY_OPTIONS: list[str] = ["A", "B", "C", "D", "E"]

    def apply_global_styles() -> None:
        """No-op when the optional engine/UI package is unavailable."""
        return None

    def run_dashboard_simulation(**kwargs: Any) -> dict[str, Any]:
        """Fallback simulation returning a structured error snapshot."""
        return _error_snapshot(
            "northline engine package is not installed; "
            "run `pip install -e .` and retry."
        )

    class LiveArbitrageFeed:  # type: ignore[no-redef]
        """Fallback live feed returning a structured error snapshot."""

        def __init__(self, **kwargs: Any) -> None:
            self._kwargs = kwargs

        def get_latest_snapshot(self) -> dict[str, Any]:
            return _error_snapshot(
                "northline engine package is not installed; "
                "live feed unavailable."
            )

        def close(self) -> None:
            pass


def _error_snapshot(message: str) -> dict[str, Any]:
    """Build a minimal snapshot dict so pages render an error, not a crash."""
    return {
        "summary": {
            "error": message,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "feed_version": 0,
            "ws_connected": False,
            "ws_status": "Unavailable",
            "ws_ticks": 0,
            "verified_relationships": 0,
            "paper_trades_executed": 0,
        }
    }


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DEFAULT_REST_URL = "https://api.predict.fun"
TESTNET_REST_URL = "https://api-testnet.predict.fun"
# Venue lock: only predict.fun hosts (plus localhost for local dev).
ALLOWED_REST_HOSTS = frozenset(
    {"api.predict.fun", "api-testnet.predict.fun", "localhost", "127.0.0.1"}
)
REFRESH_MAP: dict[str, float] = {
    "100ms": 0.1,
    "500ms": 0.5,
    "1s": 1.0,
    "5s": 5.0,
    "15s": 15.0,
}
SIMULATION_CACHE_TTL_S = 60

st.set_page_config(
    page_title="Northline — Predict.fun Market Monitor",
    page_icon=":material/analytics:",
    layout="wide",
)
apply_global_styles()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _auth_configured() -> bool:
    """Return True when Streamlit OIDC auth secrets are present."""
    try:
        return "auth" in st.secrets
    except Exception:  # secrets file absent or unreadable
        logger.debug("st.secrets unavailable", exc_info=True)
        return False


def _is_logged_in() -> bool:
    """Safe wrapper around st.user.is_logged_in (may raise without auth)."""
    try:
        return bool(st.user.is_logged_in)
    except Exception:
        logger.debug("st.user unavailable", exc_info=True)
        return False


def _configured_secret_api_key() -> str:
    """Read API key from Streamlit secrets, falling back to the environment."""
    try:
        val = st.secrets.get("PREDICT_FUN_API_KEY")
        if val:
            return str(val).strip()
    except Exception:
        logger.debug("PREDICT_FUN_API_KEY not in st.secrets", exc_info=True)
    return os.environ.get("PREDICT_FUN_API_KEY", "").strip()


def _validate_rest_url(raw_url: str) -> str:
    """Allowlist-validate the REST base URL; fall back to mainnet on failure.

    Prevents SSRF-style redirection to arbitrary hosts via the sidebar field.
    """
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return DEFAULT_REST_URL
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    is_localhost = host in {"localhost", "127.0.0.1"}
    scheme_ok = parsed.scheme == "https" or (is_localhost and parsed.scheme == "http")
    if not scheme_ok or host not in ALLOWED_REST_HOSTS:
        logger.warning("Rejected REST URL %r (host=%r); using default", url, host)
        st.warning(
            f"REST URL `{url}` is not an allowed predict.fun host; "
            f"using `{DEFAULT_REST_URL}`.",
            icon=":material/warning:",
        )
        return DEFAULT_REST_URL
    return url


def _safe_summary(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Return snapshot['summary'] as a dict, tolerating malformed snapshots."""
    if not isinstance(snapshot, dict):
        return {}
    summary = snapshot.get("summary")
    return summary if isinstance(summary, dict) else {}


def _feed_fingerprint(api_key: str, rest_url: str, bankroll: float, dry_run: bool) -> str:
    """Hash feed config so a changed key/URL/bankroll/mode rebuilds the feed."""
    raw = f"{api_key}|{rest_url}|{bankroll}|{dry_run}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def get_live_arbitrage_feed(
    api_key: str,
    rest_url: str,
    bankroll: float,
    dry_run: bool = False,
) -> LiveArbitrageFeed:
    """Return the per-session live feed, rebuilding it when config changes.

    Previously this used ``@st.cache_resource``, which shares one feed —
    and its API key — across every user session. Per-session storage fixes
    that leak and lets us close stale WebSocket connections on rebuild.
    """
    fingerprint = _feed_fingerprint(api_key, rest_url, bankroll, dry_run)
    existing = st.session_state.get("live_feed")
    if existing is not None and st.session_state.get("live_feed_fp") == fingerprint:
        return existing  # type: ignore[return-value]
    if existing is not None and hasattr(existing, "close"):
        try:
            existing.close()
        except Exception:
            logger.debug("Failed to close stale live feed", exc_info=True)
    feed = LiveArbitrageFeed(
        api_key=api_key,
        rest_base_url=rest_url,
        paper_capital_usd=bankroll,
        dry_run=dry_run,
    )
    st.session_state["live_feed"] = feed
    st.session_state["live_feed_fp"] = fingerprint
    return feed


@st.cache_data(ttl=f"{SIMULATION_CACHE_TTL_S}s", max_entries=16)
def load_cached_simulation(
    sim_mode: str,
    api_key: str,
    rest_base_url: str,
    paper_bankroll: float,
) -> dict[str, Any]:
    """Cached dashboard simulation (60s TTL; invalidated on key/network change)."""
    return run_dashboard_simulation(
        sim_mode=sim_mode,
        seed=42,
        api_key=api_key,
        rest_base_url=rest_base_url,
        paper_capital_usd=paper_bankroll,
    )


def _fetch_snapshot(
    sim_mode: str,
    api_key: str,
    rest_url: str,
    bankroll: float,
) -> dict[str, Any]:
    """Fetch a snapshot, converting any engine failure into an error snapshot."""
    try:
        return load_cached_simulation(
            sim_mode=sim_mode,
            api_key=api_key,
            rest_base_url=rest_url,
            paper_bankroll=bankroll,
        )
    except Exception as exc:
        logger.exception("Simulation snapshot failed")
        return _error_snapshot(f"Simulation failed: {exc}")


# ---------------------------------------------------------------------------
# Callbacks (session_state mutation is only allowed inside callbacks)
# ---------------------------------------------------------------------------
def _close_session_feed() -> None:
    feed = st.session_state.pop("live_feed", None)
    st.session_state.pop("live_feed_fp", None)
    if feed is not None and hasattr(feed, "close"):
        try:
            feed.close()
        except Exception:
            logger.debug("Failed to close live feed during refresh", exc_info=True)


def reset_filters() -> None:
    st.session_state["sim_mode"] = "Deterministic"
    st.session_state["live_dry_run"] = False
    st.session_state["strategies"] = []
    st.session_state["market_category_filter"] = "All"
    _close_session_feed()
    load_cached_simulation.clear()


def refresh_now() -> None:
    _close_session_feed()
    load_cached_simulation.clear()


def _on_api_key_change() -> None:
    entered = sanitize_api_key(st.session_state.get("session_api_key"))
    if entered:
        st.session_state["sim_mode"] = "Live"
        _close_session_feed()
        load_cached_simulation.clear()


def clear_session_api_key() -> None:
    """Clear the masked credential and close any feed using it."""
    st.session_state["session_api_key"] = ""
    _close_session_feed()
    load_cached_simulation.clear()


def _on_network_change() -> None:
    net = st.session_state.get("live_network") or "Mainnet"
    if net == "Testnet":
        st.session_state["live_rest_url"] = TESTNET_REST_URL
        st.session_state["sim_mode"] = "Live"
    else:
        st.session_state["live_rest_url"] = DEFAULT_REST_URL
        st.session_state["sim_mode"] = "Live"
    load_cached_simulation.clear()


# ---------------------------------------------------------------------------
# Session init (must run before widget instantiation)
# ---------------------------------------------------------------------------
if "manual_paper_fills" not in st.session_state:
    st.session_state["manual_paper_fills"] = []

env_or_secret_key = _configured_secret_api_key()
if st.session_state.get("sim_mode") == "Live Dry Run":
    st.session_state["sim_mode"] = "Live"
    st.session_state.setdefault("live_dry_run", True)
elif st.session_state.get("sim_mode") == "Live Read-Only":
    st.session_state["sim_mode"] = "Live"
if env_or_secret_key and "sim_mode" not in st.session_state:
    st.session_state["sim_mode"] = "Live"

# ---------------------------------------------------------------------------
# Auth gate
# ---------------------------------------------------------------------------
if _auth_configured() and not _is_logged_in():
    st.title("Northline 2.0 sign in", anchor=False)
    st.info(
        "Sign in with your configured OpenID Connect provider to access the Northline 2.0 dashboard.",
        title="Authentication required",
        icon=":material/lock:",
    )
    if st.button("Log in", icon=":material/login:", type="primary"):
        st.login()
    st.stop()

# ---------------------------------------------------------------------------
# Navigation (only include pages whose files exist)
# ---------------------------------------------------------------------------
_PAGE_DEFS: list[tuple[str, str, str, str]] = [
    ("app_pages/overview.py", "Overview", ":material/dashboard:",
     "Paper KPIs, trade PnL vs locked capital, and structured-asset market depth."),
    ("app_pages/live_trading.py", "Live trading & orderbook", ":material/candlestick_chart:",
     "Live Predict.fun structured-asset prices, dual YES/NO orderbook depth, and isolated paper dry-run previews."),
    ("app_pages/opportunities.py", "Opportunities", ":material/bolt:",
     "Executed paper arbitrage trades with right-side inspection drawer and ranked candidates."),
    ("app_pages/markets.py", "Markets", ":material/storefront:",
     "Monitored Predict.fun markets with structured asset metadata, order-book depth ladders, and canonical proofs."),
    ("app_pages/risk.py", "Risk", ":material/shield:",
     "Paper bankroll, per-market exposure, and live circuit-breaker health."),
    ("app_pages/audit_ledger.py", "Audit ledger", ":material/receipt_long:",
     "Tamper-evident SHA-256 hash-chained event log with CSV and JSONL export."),
]

pages: list[st.Page] = []
for path, title, icon, help_text in _PAGE_DEFS:
    if Path(path).exists():
        pages.append(st.Page(path, title=title, icon=icon, help=help_text))
    else:
        logger.warning("Dashboard page missing: %s", path)

if not pages:
    st.error(
        "No dashboard pages found under `app_pages/`. "
        "The `northline` package and page modules are missing from this checkout.",
        icon=":material/error:",
    )
    st.stop()

page = st.navigation(pages, position="top")

# ---------------------------------------------------------------------------
# Sidebar controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("**Northline 2.0 control panel**")
    st.markdown(
        ":green-badge[:material/shield_lock: Paper-only] "
        ":blue-badge[:material/token: Structured assets] "
        ":violet-badge[:material/verified: predict.fun]"
    )
    st.caption("All safety locks active. Zero private keys or live order submission.")

    with st.container(border=True):
        st.markdown("**Simulation & refresh**")
        paper_bankroll = st.number_input(
            "Paper bankroll (USD)",
            min_value=50,
            max_value=10000,
            value=300,
            step=50,
            key="paper_bankroll",
            help="Simulated paper capital allocated across the configured Predict.fun asset scope.",
        )
        auto_refresh = st.segmented_control(
            "Auto-refresh",
            ["Off", "100ms", "500ms", "1s", "5s", "15s"],
            default="5s",
            required=True,
            key="auto_refresh",
            help="Refreshes the read-only market search. REST polling is rate-limited and rotates through eligible structured-asset markets; no orders are sent.",
        )
        st.button(
            "Refresh data now",
            key="refresh_now",
            icon=":material/sync:",
            width="stretch",
            on_click=refresh_now,
        )

    with st.container(border=True):
        st.markdown("**Live Predict.fun read-only feed**")
        live_network = st.segmented_control(
            "Network",
            ["Mainnet", "Testnet"],
            default="Mainnet",
            required=True,
            key="live_network",
            on_change=_on_network_change,
            help="Predict.fun documents x-api-key authentication for REST reads. Use an API key authorized for the selected network.",
        )
        session_key = st.text_input(
            "Read-only API key (session only)",
            type="password",
            key="session_api_key",
            placeholder="Paste PREDICT_FUN_API_KEY…",
            help="Masked password input. The app keeps it in this session's server memory only; it is not bound to the URL or written to the ledger. Use HTTPS and prefer Streamlit secrets/environment variables for deployment. Testnet requests omit the key.",
            on_change=_on_api_key_change,
        )
        st.button(
            "Clear session key",
            key="clear_session_api_key_btn",
            disabled=not bool(sanitize_api_key(session_key)),
            on_click=clear_session_api_key,
            width="stretch",
        )
        live_rest_url_raw = st.text_input(
            "REST base URL",
            value=DEFAULT_REST_URL,
            key="live_rest_url",
        )
        clean_session_key = sanitize_api_key(session_key)
        if clean_session_key and live_network == "Testnet":
            st.caption(":blue-badge[:material/science: Session key stored for this session; omitted from Testnet requests]")
        elif clean_session_key:
            st.caption(":green-badge[:material/key: Session key active — live feed ready]")
        elif env_or_secret_key and live_network == "Testnet":
            st.caption(":blue-badge[:material/science: Deployment key loaded but omitted from Testnet requests]")
        elif env_or_secret_key:
            st.caption(":green-badge[:material/check_circle: Key loaded from secrets/env]")
        elif live_network == "Testnet":
            st.caption(":blue-badge[:material/science: Testnet selected (documented REST reads are keyless)]")
        else:
            st.caption(":orange-badge[:material/info: No live key set (replay ready)]")

    if _auth_configured() and _is_logged_in():
        if st.button("Log out", key="logout_btn", icon=":material/logout:", width="stretch"):
            st.logout()

with st.container(horizontal=True, vertical_alignment="center"):
    st.title(page.title, icon=page.icon, anchor=False)
    st.button(
        "Reset filters",
        key="reset_filters",
        icon=":material/restart_alt:",
        type="tertiary",
        on_click=reset_filters,
    )

with st.container(horizontal=True, vertical_alignment="bottom"):
    selected_mode = st.segmented_control(
        "Data & simulation mode",
        ["Deterministic", "Realistic faults", "Live"],
        default="Deterministic",
        required=True,
        key="sim_mode",
        bind="query-params",
    )
    if selected_mode == "Live":
        dry_run_enabled = st.toggle(
            "Dry-run paper simulation",
            value=False,
            key="live_dry_run",
            help="Off: live market data only. On: simulate risk-approved paper fills from live read-only books. Neither mode sends orders.",
        )
    else:
        dry_run_enabled = False
    selected_strategies = st.pills(
        "Strategies",
        STRATEGY_OPTIONS,
        selection_mode="multi",
        key="strategies",
        bind="query-params",
    )
    selected_category = st.pills(
        "Market category",
        ["All", "Crypto", "Sports"],
        selection_mode="single",
        default="All",
        key="market_category_filter",
    )

selected_mode = selected_mode or "Deterministic"
active_mode = (
    "Live Dry Run" if selected_mode == "Live" and dry_run_enabled
    else "Live Read-Only" if selected_mode == "Live"
    else selected_mode
)
active_category = selected_category or "All"
if active_mode == "Live Dry Run":
    st.warning(
        "Live book data is read-only. Dry Run only simulates eligible paper fills; there is no order signing, live order submission, cancellation, or fund movement.",
        icon=":material/science:",
    )
active_strategies = list(selected_strategies) if selected_strategies else []
effective_api_key = sanitize_api_key(st.session_state.get("session_api_key")) or sanitize_api_key(
    env_or_secret_key
)
live_rest_url = _validate_rest_url(live_rest_url_raw)
# UI boundary: widget returns int; engine converts to Decimal immediately.
bankroll_float = float(paper_bankroll)
filter_summary = ", ".join(active_strategies) if active_strategies else "All strategies"

# ---------------------------------------------------------------------------
# Snapshot loading + auto-refresh strips
# ---------------------------------------------------------------------------
snapshot: dict[str, Any]

if auto_refresh in REFRESH_MAP and active_mode in {"Live Read-Only", "Live Dry Run"}:
    live_feed = get_live_arbitrage_feed(
        api_key=effective_api_key,
        rest_url=live_rest_url,
        bankroll=bankroll_float,
        dry_run=(active_mode == "Live Dry Run"),
    )
    try:
        snapshot = live_feed.get_latest_snapshot()
    except Exception as exc:
        logger.exception("Live snapshot failed")
        snapshot = _error_snapshot(f"Live feed failed: {exc}")
    st.session_state["northline_snapshot"] = snapshot
    st.session_state["_rendered_feed_version"] = _safe_summary(snapshot).get("feed_version", 0)

    @st.fragment(run_every=REFRESH_MAP[auto_refresh])
    def _live_ws_arbitrage_strip() -> None:
        try:
            fresh = live_feed.get_latest_snapshot()
        except Exception as exc:
            logger.exception("Live fragment snapshot failed")
            st.caption(f":red-badge[:material/error: Live feed error: {exc}]")
            return
        fs = _safe_summary(fresh)
        cur_ver = fs.get("feed_version", 0)
        prev_ver = st.session_state.get("_rendered_feed_version", 0)
        if cur_ver > prev_ver:
            st.session_state["_rendered_feed_version"] = cur_ver
            st.session_state["northline_snapshot"] = fresh
            st.rerun(scope="app")
        search = fs.get("search", {}) if isinstance(fs.get("search"), dict) else {}
        scan_badge = ":green-badge[:material/search: Automated market search]"
        st.caption(
            f"{scan_badge} ({auto_refresh}) · {fs.get('ws_status', 'REST polling')} · "
            f"Eligible markets: **{search.get('eligible_markets', 0)}** · "
            f"Scanned: **{search.get('markets_scanned', fs.get('ws_ticks', 0))}** · "
            f"Verified opportunities: **{fs.get('verified_relationships', 0)}** · "
            f"Updated: `{fs.get('fetched_at_utc', '—')}`"
        )

    _live_ws_arbitrage_strip()
elif auto_refresh in REFRESH_MAP:
    # Non-live auto-refresh reuses the 60s cache so 100ms ticks don't
    # re-run the simulation engine on every fragment execution.
    snapshot = _fetch_snapshot(active_mode, effective_api_key, live_rest_url, bankroll_float)
    st.session_state["northline_snapshot"] = snapshot

    @st.fragment(run_every=REFRESH_MAP[auto_refresh])
    def _live_status_strip() -> None:
        fresh = _fetch_snapshot(active_mode, effective_api_key, live_rest_url, bankroll_float)
        st.session_state["northline_snapshot"] = fresh
        s = _safe_summary(fresh)
        st.caption(
            f":green-badge[:material/bolt: Live auto-refresh ({auto_refresh})] · "
            f"Mode: **{active_mode}** · Filter: **{filter_summary}** · "
            f"Updated: `{s.get('fetched_at_utc', '—')}` · Trades: **{s.get('paper_trades_executed', 0)}**"
        )

    _live_status_strip()
else:
    if active_mode in {"Live Read-Only", "Live Dry Run"}:
        live_feed = get_live_arbitrage_feed(
            api_key=effective_api_key,
            rest_url=live_rest_url,
            bankroll=bankroll_float,
            dry_run=(active_mode == "Live Dry Run"),
        )
        try:
            snapshot = live_feed.get_latest_snapshot()
        except Exception as exc:
            logger.exception("Live snapshot failed")
            snapshot = _error_snapshot(f"Live feed failed: {exc}")
    else:
        snapshot = _fetch_snapshot(active_mode, effective_api_key, live_rest_url, bankroll_float)
    st.session_state["northline_snapshot"] = snapshot
    st.caption(
        f"Active view: **{active_mode}** · **{filter_summary}** · "
        f"Snapshot: `{_safe_summary(snapshot).get('fetched_at_utc', '—')}` · "
        f"Scope: structured assets on `predict.fun` (`paper_only=True`)"
    )

summary = _safe_summary(snapshot)
if summary.get("error"):
    st.error(
        summary["error"],
        title="Live read-only connection requires configuration",
        icon=":material/error:",
    )

page.run()
