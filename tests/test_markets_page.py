"""Streamlit integration regressions for stale-but-inspectable books."""

from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_unscored_stale_book_still_shows_quotes_and_source_age():
    page = Path(__file__).resolve().parents[1] / "app_pages" / "markets.py"
    app = AppTest.from_file(page)
    app.session_state["northline_snapshot"] = {
        "markets": [{"market_id": 7, "title": "Stale BNB market", "underlying": "BNB"}],
        "books": {
            "7": {
                "market_id": 7,
                "timestamp_ms": 1,
                "best_bid": "0.40",
                "best_ask": "0.50",
                "yes_bids": [["0.40", "100"]],
                "yes_asks": [["0.50", "100"]],
            }
        },
        "signals": [],
        "alerts": [{"market_id": 7, "kind": "stale", "detail": "old source quote"}],
        "price_history": [],
    }

    app.run()

    assert not app.exception
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Best bid"] == "0.40"
    assert metrics["Best ask"] == "0.50"
    assert metrics["Spread"] == "2,222.2 bps"
    captions = [caption.value for caption in app.caption]
    source_caption = next(caption for caption in captions if caption.startswith("Source update:"))
    assert "Age: —" not in source_caption
    assert "stale" in source_caption.lower()
