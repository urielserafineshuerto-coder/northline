"""Safety configuration for the current paper-only Northline build.

The application is locked to Predict.fun and paper execution. Asset scope is
configurable: ("*",) means all markets with an explicit structured asset
symbol; an explicit tuple restricts discovery to those symbols. This build
has no live order path; changing asset scope does not enable trading.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from math import isfinite
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]


class SafetyViolationError(ValueError):
    """Raised when a configuration override breaches a safety lock."""


@dataclass(frozen=True)
class Settings:
    """Immutable engine settings with hard safety locks."""

    assets: tuple[str, ...] = ("*",)
    allowed_venue: str = "predict.fun"
    paper_only: bool = True
    mode: str = "replay"
    rest_base_url: str = "https://api.predict.fun"
    ws_url: str = "wss://ws.predict.fun/ws"
    api_key_env: str = "PREDICT_FUN_API_KEY"
    markets_path: str = "/v1/markets"
    orderbook_path_template: str = "/v1/markets/{market_id}/orderbook"
    request_timeout_s: float = 5.0
    max_requests_per_minute: int = 120
    min_guaranteed_profit_usd: Decimal = Decimal("0.05")
    min_net_edge_bps: int = 100
    min_settlement_confidence: Decimal = Decimal("1.0")
    total_paper_capital_usd: Decimal = Decimal("300.00")
    max_capital_per_opportunity_usd: Decimal = Decimal("100.00")
    max_capital_per_market_usd: Decimal = Decimal("150.00")
    max_concurrent_exposure_usd: Decimal = Decimal("250.00")
    max_unhedged_exposure_usd: Decimal = Decimal("25.00")
    daily_loss_limit_usd: Decimal = Decimal("15.00")
    max_drawdown_pct: Decimal = Decimal("0.10")
    slippage_buffer_bps: int = 10
    safety_buffer_usd: Decimal = Decimal("0.02")
    ledger_db_path: str = "northline_ledger.db"
    history_db_path: str = "northline_history.db"
    max_staleness_ms: float = 2500.0

    def __post_init__(self) -> None:
        if isinstance(self.assets, (str, bytes)):
            raise SafetyViolationError("assets must be a sequence of symbols, not a string")
        try:
            if any(not isinstance(asset, str) for asset in self.assets):
                raise SafetyViolationError("each configured asset must be a string symbol")
            assets = tuple(asset.strip().upper() for asset in self.assets)
        except TypeError as exc:
            raise SafetyViolationError("assets must be a non-empty sequence of symbols") from exc
        if not assets:
            raise SafetyViolationError("assets must contain '*' or at least one structured asset symbol")
        if assets != ("*",) and (
            "*" in assets
            or len(set(assets)) != len(assets)
            or any(not asset.isalnum() for asset in assets)
        ):
            raise SafetyViolationError(
                "assets must be ('*',) or unique alphanumeric symbols without wildcards"
            )
        object.__setattr__(self, "assets", assets)
        if self.allowed_venue != "predict.fun":
            raise SafetyViolationError(
                f"Venue lock breached: allowed_venue must be 'predict.fun', "
                f"got {self.allowed_venue!r}"
            )
        if self.paper_only is not True:
            raise SafetyViolationError(
                "Paper-only lock breached: paper_only must be True"
            )
        if self.mode not in ("replay", "live_read_only"):
            raise SafetyViolationError(f"Unknown mode: {self.mode!r}")
        decimal_fields = {
            "min_guaranteed_profit_usd": self.min_guaranteed_profit_usd,
            "min_settlement_confidence": self.min_settlement_confidence,
            "total_paper_capital_usd": self.total_paper_capital_usd,
            "max_capital_per_opportunity_usd": self.max_capital_per_opportunity_usd,
            "max_capital_per_market_usd": self.max_capital_per_market_usd,
            "max_concurrent_exposure_usd": self.max_concurrent_exposure_usd,
            "max_unhedged_exposure_usd": self.max_unhedged_exposure_usd,
            "daily_loss_limit_usd": self.daily_loss_limit_usd,
            "max_drawdown_pct": self.max_drawdown_pct,
            "safety_buffer_usd": self.safety_buffer_usd,
        }
        for name, value in decimal_fields.items():
            if not isinstance(value, Decimal) or not value.is_finite():
                raise SafetyViolationError(f"{name} must be a finite Decimal")
        positive_limits = {
            "total_paper_capital_usd": self.total_paper_capital_usd,
            "max_capital_per_opportunity_usd": self.max_capital_per_opportunity_usd,
            "max_capital_per_market_usd": self.max_capital_per_market_usd,
            "max_concurrent_exposure_usd": self.max_concurrent_exposure_usd,
            "max_unhedged_exposure_usd": self.max_unhedged_exposure_usd,
            "daily_loss_limit_usd": self.daily_loss_limit_usd,
        }
        for name, value in positive_limits.items():
            if value <= Decimal("0"):
                raise SafetyViolationError(f"{name} must be positive")
        if self.max_drawdown_pct <= Decimal("0") or self.max_drawdown_pct > Decimal("1"):
            raise SafetyViolationError("max_drawdown_pct must be in (0, 1]")
        if self.min_guaranteed_profit_usd < Decimal("0"):
            raise SafetyViolationError("Minimum guaranteed profit cannot be negative")
        if self.min_net_edge_bps < 100:
            raise SafetyViolationError("min_net_edge_bps must be at least 100 (1% net guaranteed ROI)")
        if self.slippage_buffer_bps < 0 or self.safety_buffer_usd < Decimal("0"):
            raise SafetyViolationError("Execution buffers cannot be negative")
        if (
            not isfinite(self.max_staleness_ms)
            or not isfinite(self.request_timeout_s)
            or self.max_staleness_ms <= 0
            or self.request_timeout_s <= 0
        ):
            raise SafetyViolationError("Timeout and staleness limits must be finite and positive")
        if self.max_requests_per_minute <= 0:
            raise SafetyViolationError("max_requests_per_minute must be positive")
        if not Decimal("0") <= self.min_settlement_confidence <= Decimal("1"):
            raise SafetyViolationError("min_settlement_confidence must be in [0, 1]")


def _dec(value: Any, default: str) -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def load_settings(path: str | Path | None = None) -> Settings:
    """Load Settings from a TOML file, enforcing safety locks.

    Defaults to ``config.default.toml`` next to the repo root when present.
    """
    candidate = Path(path) if path else Path("config.default.toml")
    if not candidate.exists():
        return Settings()
    with candidate.open("rb") as fh:
        raw = tomllib.load(fh)

    safety = raw.get("safety", {})
    pf = raw.get("predict_fun", {})
    thr = raw.get("thresholds", {})
    risk = raw.get("risk", {})
    exe = raw.get("execution", {})
    ob = raw.get("orderbook", {})
    storage = raw.get("storage", {})

    assets_raw = safety.get("assets", ["*"])
    if not isinstance(assets_raw, list) or any(not isinstance(asset, str) for asset in assets_raw):
        raise SafetyViolationError("safety.assets must be an array of string symbols")
    assets = tuple(assets_raw)
    return Settings(
        assets=assets,
        allowed_venue=str(safety.get("allowed_venue", "predict.fun")),
        paper_only=bool(safety.get("paper_only", True)),
        mode=str(pf.get("mode", "replay")),
        rest_base_url=str(pf.get("rest_base_url", "https://api.predict.fun")),
        ws_url=str(pf.get("ws_url", "wss://ws.predict.fun/ws")),
        api_key_env=str(pf.get("api_key_env", "PREDICT_FUN_API_KEY")),
        markets_path=str(pf.get("markets_path", "/v1/markets")),
        orderbook_path_template=str(
            pf.get("orderbook_path_template", "/v1/markets/{market_id}/orderbook")
        ),
        request_timeout_s=float(pf.get("request_timeout_s", 5.0)),
        max_requests_per_minute=int(pf.get("max_requests_per_minute", 120)),
        min_guaranteed_profit_usd=_dec(
            thr.get("min_guaranteed_profit_usd"), "0.05"
        ),
        min_net_edge_bps=int(thr.get("min_net_edge_bps", 100)),
        min_settlement_confidence=_dec(
            thr.get("min_settlement_confidence"), "1.0"
        ),
        total_paper_capital_usd=_dec(risk.get("total_paper_capital_usd"), "300.00"),
        max_capital_per_opportunity_usd=_dec(
            risk.get("max_capital_per_opportunity_usd"), "100.00"
        ),
        max_capital_per_market_usd=_dec(
            risk.get("max_capital_per_market_usd"), "150.00"
        ),
        max_concurrent_exposure_usd=_dec(
            risk.get("max_concurrent_exposure_usd"), "250.00"
        ),
        max_unhedged_exposure_usd=_dec(
            risk.get("max_unhedged_exposure_usd"), "25.00"
        ),
        daily_loss_limit_usd=_dec(risk.get("daily_loss_limit_usd"), "15.00"),
        max_drawdown_pct=_dec(risk.get("max_drawdown_pct"), "0.10"),
        slippage_buffer_bps=int(exe.get("slippage_buffer_bps", 10)),
        safety_buffer_usd=_dec(exe.get("safety_buffer_usd"), "0.02"),
        ledger_db_path=str(storage.get("ledger_db_path", "northline_ledger.db")),
        history_db_path=str(storage.get("history_db_path", "northline_history.db")),
        max_staleness_ms=float(ob.get("max_staleness_ms", 2500.0)),
    )


def default_settings() -> Settings:
    """Return the locked default settings."""
    return Settings()
