# Northline Market Hunter

Northline is a **read-only Predict.fun market-quality scanner**. It discovers open structured-asset markets and ranks current books by spread, visible two-sided depth, and freshness. It is not an arbitrage bot, outcome predictor, fair-value model, trading recommendation, or execution system.

## What the hunter reports

Each market gets a transparent 0–100 quality score:

- **Spread (40%)** — tighter YES bid/ask spread scores higher.
- **Two-sided visible depth (35%)** — the thinner of the bid/ask notional in the top three levels, capped at the configured depth target, scores higher.
- **Freshness (25%)** — a newer venue book timestamp scores higher; missing, stale, malformed, or crossed books are excluded and produce alerts.

With the default configuration, the score is the sum of `40 × max(0, 1 − min(spread / 0.10, 1))`, `35 × min(1, thinner_top_three_level_notional / $100)`, and `25 × max(0, 1 − min(book_age / 2500 ms, 1))`. Displayed spread bps are `(best_ask − best_bid) × 10,000`. All three score inputs are configurable in `config.default.toml`. The tiers are `high_quality` (75+), `watch` (50–74.99), and `low_quality` (<50). These tiers describe quote conditions only.

The search also reports an independent, configurable screen: spread at or below `$0.10`, at least `$100` visible notional on the thinner side across the top three levels, and a book no older than `2500 ms`. The spread and depth defaults can be changed with `market_quality.max_spread` and `market_quality.min_balanced_depth_usd`; freshness uses `orderbook.max_staleness_ms`. Markets that miss the spread or depth screen remain in the scan with explicit failure reasons. Stale or otherwise invalid books are excluded from scored results and surfaced as data-quality alerts. These are adjustable monitoring defaults, not validated risk or profitability cutoffs.

The scanner emits **no buy/sell direction, fair-value estimate, outcome confidence, trade, paper fill, guaranteed profit, or P&L**. Neither a quality score nor passing the screen is evidence of profitability.

## Run it

```bash
python -m venv .venv
. .venv/bin/activate                  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .

# Optional Predict.fun protocol SDK (includes order-building / signing capabilities)
pip install -e '.[predict-fun-sdk]'

# Deterministic offline market-quality demo
python -m northline run-sim --in-memory

# One live, read-only scan; or continuous hunting until Ctrl-C
python -m northline hunt
python -m northline hunt --watch --interval 15

# Dashboard
streamlit run streamlit_app.py --server.address=127.0.0.1 --server.port=8501
```

`hunt` discovers up to **10,000** open markets by default and scans the full discovered universe each cycle; orderbooks are fetched in batches of at most **100**. Request rate limits still apply, so a full-universe cycle may take longer than the requested interval. JSON Lines include scan coverage, signal scores, data-quality reasons, and alerts. `markets_scanned` counts parsed book snapshots; `markets_scored` counts books that passed validation and produced a quality signal. `coverage_ratio` and `coverage_complete` reflect scored coverage of the eligible universe, so stale/crossed/malformed or missing snapshots, and an incomplete market directory, are reported as incomplete. Use `--market-limit` to set a smaller universe or `--markets-per-cycle` to choose a rotating slice.

The dashboard starts in offline Replay mode. To fetch live data, explicitly select **Live read-only**. Mainnet REST reads require `PREDICT_FUN_API_KEY` from an environment variable or deployment secret. Testnet REST may be keyless. The key is read-only and is never signing or order-placement authorization.

## Rust scanner core

A dependency-free Rust implementation of the offline market-quality core lives in `rust/northline/`. It uses checked fixed-point arithmetic, requires explicit active/open metadata and structured asset identity, validates complete books, rejects stale/crossed/malformed data, ranks by the same spread/depth/freshness score, and reports per-component scores, criteria failures, alerts, and scan-coverage diagnostics.

```bash
cargo test --workspace
cargo run -p northline-rs -- demo
```

The Rust crate currently accepts typed market and book snapshots through its library API and ships with a deterministic in-memory demo. It intentionally has **no HTTP, signing, wallet, order, or funds-movement implementation**. The Python adapter and Streamlit dashboard remain the integrated app; Rust is an independently testable scanner core until a safe, verified adapter/bridge is designed. No Rust command makes network requests.

## Architecture

- `northline/adapters/predict_fun.py` — read-only Predict.fun REST adapter, cursor pagination, batch orderbooks, request pacing, and worker-safe sessions.
- `northline/discovery.py` / `northline/search.py` — structured market filtering, bounded full-universe/rotating scans, and book batching.
- `northline/market_quality.py` — Decimal-based quality score and non-directional signal schema.
- `northline/engine.py` / `northline/integrity.py` — stale/crossed data checks, quality scoring, ranking, and alerts.
- `northline/live_feed.py` / `streamlit_app.py` — cached per-session read-only feed and dashboard.

## SDK and design references

The official Python SDK is available as an explicit optional install: `pip install -e '.[predict-fun-sdk]'`. The scanner continues to use its allowlisted read-only REST adapter: the SDK is a protocol/order-building library, not a REST market-discovery client, and Northline does not call its signing, approval, or transaction APIs. See [market-data and market-maker inspirations](docs/market-data-and-market-maker-inspirations.md) for how we apply monitoring ideas from Predict.fun market makers and Hummingbot without adopting order execution.

## Safety

No network write path exists in the hunter. Starting Replay mode does not contact Predict.fun. Live mode only reads open-market metadata and orderbooks. A higher score is not a forecast or assurance of execution or profit; venue data may change, and displayed depth is not a fill guarantee.
