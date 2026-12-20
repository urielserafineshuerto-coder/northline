"""Safety-lock tests: BNB-only, predict.fun-only, paper-only."""

import pytest

from northline.config import SafetyViolationError, Settings, default_settings, load_settings


def test_defaults_locked():
    s = default_settings()
    assert s.assets == ("BNB",)
    assert s.allowed_venue == "predict.fun"
    assert s.paper_only is True


def test_asset_lock():
    with pytest.raises(SafetyViolationError):
        Settings(assets=("BNB", "BTC"))


def test_venue_lock():
    with pytest.raises(SafetyViolationError):
        Settings(allowed_venue="polymarket")


def test_paper_only_lock():
    with pytest.raises(SafetyViolationError):
        Settings(paper_only=False)


def test_load_settings_from_repo_config():
    s = load_settings("config.default.toml")
    assert s.assets == ("BNB",)
    assert s.paper_only is True


def test_minimum_net_edge_is_one_percent_and_cannot_be_lowered():
    assert default_settings().min_net_edge_bps == 100
    with pytest.raises(SafetyViolationError, match="at least 100"):
        Settings(min_net_edge_bps=99)


def test_negative_risk_limits_rejected():
    with pytest.raises(SafetyViolationError):
        Settings(max_capital_per_opportunity_usd=-1)
