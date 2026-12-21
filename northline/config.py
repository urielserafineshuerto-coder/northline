"""Configuration for the read-only Predict.fun market-quality hunter."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]


_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class SafetyViolationError(ValueError):
    """Raised when configuration steps outside the hunter's safe scope."""


@dataclass(frozen=True)
class Settings:
    assets: tuple[str, ...] = ("*",)
    allowed_venue: str = "predict.fun"
    mode: str = "replay"
    rest_base_url: str = "https://api.predict.fun"
    api_key_env: str = "PREDICT_FUN_API_KEY"
    markets_path: str = "/v1/markets"
    orderbook_path_template: str = "/v1/markets/{market_id}/orderbook"
    request_timeout_s: float = 5.0
    max_requests_per_minute: int = 120
    max_staleness_ms: float = 2500.0
    market_limit: int = 10_000
    page_size: int = 100
    markets_per_cycle: int = 10_000
    depth_levels: int = 3
    target_depth_usd: Decimal = Decimal("100")
    target_spread: Decimal = Decimal("0.10")
    min_balanced_depth_usd: Decimal = Decimal("100")
    max_spread: Decimal = Decimal("0.10")

    def __post_init__(self) -> None:
        if isinstance(self.assets, (str, bytes)) or not self.assets:
            raise SafetyViolationError("assets must be a non-empty sequence of symbols")
        if any(not isinstance(asset, str) for asset in self.assets):
            raise SafetyViolationError("each configured asset must be a string symbol")
        normalized = tuple(asset.strip().upper() for asset in self.assets)
        if normalized != ("*",) and (
            "*" in normalized
            or len(set(normalized)) != len(normalized)
            or any(not asset.isalnum() for asset in normalized)
        ):
            raise SafetyViolationError("assets must be ('*',) or unique alphanumeric symbols")
        object.__setattr__(self, "assets", normalized)
        if self.allowed_venue != "predict.fun":
            raise SafetyViolationError("allowed_venue must remain 'predict.fun'")
        if self.mode not in {"replay", "live_read_only"}:
            raise SafetyViolationError("mode must be replay or live_read_only")
        for name, value in (
            ("max_requests_per_minute", self.max_requests_per_minute),
            ("market_limit", self.market_limit),
            ("page_size", self.page_size),
            ("markets_per_cycle", self.markets_per_cycle),
            ("depth_levels", self.depth_levels),
        ):
            if type(value) is not int:
                raise SafetyViolationError(f"{name} must be an integer")
        for name, value in (
            ("request_timeout_s", self.request_timeout_s),
            ("max_staleness_ms", self.max_staleness_ms),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SafetyViolationError(f"{name} must be numeric")
        if not isfinite(self.request_timeout_s) or self.request_timeout_s <= 0:
            raise SafetyViolationError("request_timeout_s must be finite and positive")
        if not isfinite(self.max_staleness_ms) or self.max_staleness_ms <= 0:
            raise SafetyViolationError("max_staleness_ms must be finite and positive")
        if self.max_requests_per_minute <= 0:
            raise SafetyViolationError("max_requests_per_minute must be positive")
        if not 1 <= self.market_limit <= 10_000:
            raise SafetyViolationError("market_limit must be between 1 and 10000")
        if not 1 <= self.page_size <= 100:
            raise SafetyViolationError("page_size must be between 1 and 100")
        if not 1 <= self.markets_per_cycle <= self.market_limit:
            raise SafetyViolationError("markets_per_cycle must be within market_limit")
        if self.depth_levels <= 0:
            raise SafetyViolationError("depth_levels must be positive")
        for name, value in (
            ("target_depth_usd", self.target_depth_usd),
            ("target_spread", self.target_spread),
            ("min_balanced_depth_usd", self.min_balanced_depth_usd),
            ("max_spread", self.max_spread),
        ):
            if not isinstance(value, Decimal) or not value.is_finite() or value <= Decimal("0"):
                raise SafetyViolationError(f"{name} must be a finite positive Decimal")


def _dec(value: Any, default: str) -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def load_settings(path: str | Path | None = None) -> Settings:
    """Load the scanner's bounded data and quality settings from TOML."""
    if path:
        candidate = Path(path)
        if not candidate.is_file():
            raise FileNotFoundError(f"Config file not found: {candidate}")
    else:
        # Prefer the working directory, then the repository root, so the dashboard
        # reads the same defaults wherever it is launched from.
        candidates = (Path("config.default.toml"), _PROJECT_ROOT / "config.default.toml")
        candidate = next((item for item in candidates if item.is_file()), None)
        if candidate is None:
            return Settings()
    with candidate.open("rb") as stream:
        raw = tomllib.load(stream)
    safety = raw.get("safety", {})
    venue = raw.get("predict_fun", {})
    discovery = raw.get("discovery", {})
    book = raw.get("orderbook", {})
    quality = raw.get("market_quality", {})
    assets = safety.get("assets", ["*"])
    if not isinstance(assets, list):
        raise SafetyViolationError("safety.assets must be an array of symbols")
    return Settings(
        assets=tuple(assets),
        allowed_venue=str(safety.get("allowed_venue", "predict.fun")),
        mode=str(venue.get("mode", "replay")),
        rest_base_url=str(venue.get("rest_base_url", "https://api.predict.fun")),
        api_key_env=str(venue.get("api_key_env", "PREDICT_FUN_API_KEY")),
        markets_path=str(venue.get("markets_path", "/v1/markets")),
        orderbook_path_template=str(venue.get("orderbook_path_template", "/v1/markets/{market_id}/orderbook")),
        request_timeout_s=venue.get("request_timeout_s", 5.0),
        max_requests_per_minute=venue.get("max_requests_per_minute", 120),
        max_staleness_ms=book.get("max_staleness_ms", 2500.0),
        market_limit=discovery.get("market_limit", 10_000),
        page_size=discovery.get("page_size", 100),
        markets_per_cycle=discovery.get("markets_per_cycle", discovery.get("market_limit", 10_000)),
        depth_levels=quality.get("depth_levels", 3),
        target_depth_usd=_dec(quality.get("target_depth_usd"), "100"),
        target_spread=_dec(quality.get("target_spread"), "0.10"),
        min_balanced_depth_usd=_dec(quality.get("min_balanced_depth_usd"), "100"),
        max_spread=_dec(quality.get("max_spread"), "0.10"),
    )


def default_settings() -> Settings:
    return Settings()
