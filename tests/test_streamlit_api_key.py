"""API-key widget behavior; all inputs are fake and remain offline in Replay mode."""

from pathlib import Path

from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def test_session_api_key_can_override_a_configured_deployment_key(monkeypatch):
    monkeypatch.setenv("PREDICT_FUN_API_KEY", "deployment-probe-only")
    app = AppTest.from_file(APP_PATH).run()

    key_input = app.text_input[0]
    assert key_input.label == "Read-only API key"
    assert not key_input.disabled

    key_input.set_value("session-probe-only").run()

    assert app.session_state["session_read_only_key"] == "session-probe-only"
    assert app.text_input[0].value == "session-probe-only"
    assert not app.exception


def test_clear_session_key_clears_widget_and_session_state(monkeypatch):
    monkeypatch.delenv("PREDICT_FUN_API_KEY", raising=False)
    app = AppTest.from_file(APP_PATH).run()
    app.text_input[0].set_value("session-probe-only").run()

    clear_button = next(button for button in app.button if button.label == "Clear session key")
    clear_button.click().run()

    assert app.text_input[0].value == ""
    assert app.session_state["session_read_only_key"] == ""
    assert not app.exception


def test_deployment_key_does_not_trigger_implicit_live_requests(monkeypatch):
    monkeypatch.setenv("PREDICT_FUN_API_KEY", "deployment-probe-only")
    app = AppTest.from_file(APP_PATH).run()

    radios = {radio.label: radio.value for radio in app.radio}
    assert radios["Data source"] == "Replay"
    assert radios["Predict.fun network"] == "Testnet"
    assert any(button.label == "Switch to live Mainnet" for button in app.button)
    assert any("Read-only key set (deployment)" in caption.value for caption in app.caption)
    assert not app.exception
