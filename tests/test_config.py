"""Configuration bounds for the read-only market-quality hunter."""

from decimal import Decimal

import pytest

from northline.config import SafetyViolationError, Settings, default_settings, load_settings


def test_defaults_select_all_structured_assets_and_full_bounded_universe():
    settings = default_settings()
    assert settings.assets == ("*",)
    assert settings.allowed_venue == "predict.fun"
    assert settings.mode == "replay"
    assert settings.market_limit == 10_000
    assert settings.markets_per_cycle == 10_000
    assert settings.depth_levels == 3


def test_explicit_asset_allowlist_is_normalized():
    settings = Settings(assets=("btc", "ETH", "BNB"))
    assert settings.assets == ("BTC", "ETH", "BNB")


def test_asset_scope_rejects_empty_duplicate_or_mixed_wildcard():
    for assets in ((), ("BTC", "BTC"), ("*", "BTC"), ("BTC/USD",)):
        with pytest.raises(SafetyViolationError):
            Settings(assets=assets)


def test_venue_and_mode_are_locked_to_predict_fun_read_only():
    with pytest.raises(SafetyViolationError):
        Settings(allowed_venue="polymarket")
    with pytest.raises(SafetyViolationError):
        Settings(mode="live_trading")


def test_load_settings_reads_quality_configuration():
    settings = load_settings("config.default.toml")
    assert settings.assets == ("*",)
    assert settings.page_size == 100
    assert settings.depth_levels == 3
    assert settings.target_depth_usd == Decimal("100")
    assert settings.target_spread == Decimal("0.10")
    assert settings.min_balanced_depth_usd == Decimal("100")
    assert settings.max_spread == Decimal("0.10")


@pytest.mark.parametrize(
    "field",
    ["max_requests_per_minute", "market_limit", "page_size", "markets_per_cycle", "depth_levels"],
)
def test_integer_settings_reject_boolean_values(field):
    with pytest.raises(SafetyViolationError, match="integer"):
        Settings(**{field: True})


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("[predict_fun]", "max_requests_per_minute", "2.5"),
        ("[discovery]", "market_limit", "10.5"),
        ("[discovery]", "page_size", "2.5"),
        ("[discovery]", "markets_per_cycle", "2.5"),
        ("[market_quality]", "depth_levels", "1.5"),
    ],
)
def test_toml_integer_settings_reject_fractional_values(tmp_path, section, field, value):
    path = tmp_path / "fractional-settings.toml"
    path.write_text(f"{section}\n{field} = {value}\n", encoding="utf-8")

    with pytest.raises(SafetyViolationError, match="integer"):
        load_settings(path)


def test_market_and_quality_limits_are_bounded():
    with pytest.raises(SafetyViolationError, match="market_limit"):
        Settings(market_limit=10_001)
    with pytest.raises(SafetyViolationError, match="page_size"):
        Settings(page_size=101)
    with pytest.raises(SafetyViolationError, match="markets_per_cycle"):
        Settings(market_limit=10, markets_per_cycle=11)
    with pytest.raises(SafetyViolationError, match="target_depth_usd"):
        Settings(target_depth_usd=Decimal("0"))
    with pytest.raises(SafetyViolationError, match="max_spread"):
        Settings(max_spread=Decimal("NaN"))
    with pytest.raises(SafetyViolationError, match="min_balanced_depth_usd"):
        Settings(min_balanced_depth_usd=Decimal("0"))


def test_explicit_missing_config_path_is_an_error(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "typo.toml")


def test_default_config_is_found_from_any_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_settings().market_limit == 10_000


def test_perp_style_symbol_resolves_to_base_asset():
    from northline.canonical import from_market_payload

    assert from_market_payload({"id": 1, "underlying": "BTC/USDT:USDT"}).underlying == "BTC"
    assert from_market_payload({"id": 1, "underlying": "Binance:BTCUSDT"}).underlying == "BTC"
