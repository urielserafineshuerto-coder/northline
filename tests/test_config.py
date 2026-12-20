"""Safety tests: configurable structured assets, Predict.fun-only, paper-only."""

import pytest

from northline.config import SafetyViolationError, Settings, default_settings, load_settings


def test_defaults_scan_all_structured_assets_with_safety_locks():
    settings = default_settings()
    assert settings.assets == ("*",)
    assert settings.allowed_venue == "predict.fun"
    assert settings.paper_only is True


def test_explicit_asset_allowlist_is_normalized_and_supported():
    settings = Settings(assets=("btc", "ETH", "BNB"))
    assert settings.assets == ("BTC", "ETH", "BNB")


def test_asset_scope_rejects_empty_duplicate_or_mixed_wildcard():
    for assets in ((), ("BTC", "BTC"), ("*", "BTC"), ("BTC/USD",)):
        with pytest.raises(SafetyViolationError):
            Settings(assets=assets)


def test_venue_lock():
    with pytest.raises(SafetyViolationError):
        Settings(allowed_venue="polymarket")


def test_paper_only_lock():
    with pytest.raises(SafetyViolationError):
        Settings(paper_only=False)


def test_load_settings_from_repo_config():
    settings = load_settings("config.default.toml")
    assert settings.assets == ("*",)
    assert settings.paper_only is True


def test_minimum_net_edge_is_one_percent_and_cannot_be_lowered():
    assert default_settings().min_net_edge_bps == 100
    with pytest.raises(SafetyViolationError, match="at least 100"):
        Settings(min_net_edge_bps=99)


def test_negative_risk_limits_rejected():
    with pytest.raises(SafetyViolationError):
        Settings(max_capital_per_opportunity_usd=-1)
