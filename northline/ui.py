"""Small presentation helpers for the Streamlit web dashboard."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

import streamlit as st


GLOBAL_CSS = """
<style>
:root {
  --nl-mint: #71e2be;
  --nl-cyan: #63c7e8;
  --nl-amber: #f3bd66;
  --nl-rose: #ff7e8b;
  --nl-muted: #91a5b4;
  --nl-panel: rgba(16, 30, 42, .82);
  --nl-border: rgba(148, 177, 195, .16);
}
.stApp {
  background:
    radial-gradient(ellipse at 8% -8%, rgba(35, 106, 105, .20), transparent 38%),
    radial-gradient(ellipse at 96% 8%, rgba(46, 105, 141, .14), transparent 34%),
    #08121b;
}
.block-container { max-width: 1560px; padding-top: 1.3rem; padding-bottom: 3rem; }
[data-testid="stMetric"] {
  background: linear-gradient(145deg, rgba(19, 38, 51, .92), rgba(13, 25, 36, .92));
  border: 1px solid var(--nl-border);
  border-radius: 14px;
  padding: 16px 18px;
  min-height: 110px;
}
[data-testid="stMetricLabel"] p { color: var(--nl-muted); font-size: .82rem; }
:focus-visible { outline: 2px solid var(--nl-cyan); outline-offset: 2px; }
[data-testid="stMetricValue"] { color: #effaf8; font-weight: 650; }
[data-testid="stMetricDelta"] { font-size: .8rem; }
[data-testid="stVerticalBlockBorderWrapper"] > div { border-color: var(--nl-border); border-radius: 16px; }
[data-testid="stDataFrame"] { border: 1px solid var(--nl-border); border-radius: 12px; overflow: hidden; }
[data-testid="stSidebar"] { background: linear-gradient(180deg, #0d1a25 0%, #09131d 100%); border-right: 1px solid var(--nl-border); }
.stButton > button, [data-testid="stDownloadButton"] button { border-radius: 10px; font-weight: 600; }
.stButton > button[kind="primary"] { box-shadow: 0 0 24px rgba(113, 226, 190, .12); }
hr { border-color: var(--nl-border); }
[data-testid="stCaptionContainer"] { color: var(--nl-muted); }
@media (max-width: 760px) {
  .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: .8rem; }
  [data-testid="stMetric"] { min-height: 92px; padding: 12px; }
}
</style>
"""


def apply_global_styles() -> None:
    """Apply static CSS only; dynamic data is never interpolated into HTML."""
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


def decimal_or_zero(value: Any) -> Decimal:
    try:
        result = Decimal(str(value if value is not None else "0"))
        return result if result.is_finite() else Decimal("0")
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def float_or_zero(value: Any) -> float:
    return float(decimal_or_zero(value))


def format_usd(value: Any, *, signed: bool = False) -> str:
    amount = decimal_or_zero(value)
    prefix = "+" if signed and amount > 0 else ""
    return f"{prefix}${amount:,.2f}"


def format_bps(value: Any) -> str:
    return f"{decimal_or_zero(value):,.1f} bps"


def market_category(market: dict[str, Any]) -> str:
    """Classify only from structured category/asset metadata, never titles."""
    slug = str(market.get("category_slug", market.get("categorySlug", ""))).strip().lower()
    if any(term in slug for term in ("sport", "nba", "nfl", "soccer", "football", "tennis")):
        return "Sports"
    if any(term in slug for term in ("crypto", "token", "digital-asset")):
        return "Crypto"
    if str(market.get("underlying", "")).strip():
        return "Crypto"
    return "Other"
