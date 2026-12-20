# Northline 2.0 — Depth-Aware Predict.fun Scanner

Predict.fun · **Structured multi-asset markets** · Read-only live market data · Paper execution only · Correctness first.

The owner-authorized project policy permits *future* guarded live execution, but the current application remains paper-only: it has no signing, order creation/cancellation, or fund-movement implementation. The policy permission is not evidence of live-trading readiness.

## Hard Architectural Guarantees

- **Locked Safety Scope** (`northline/config.py`): `Settings.allowed_venue == "predict.fun"` and `paper_only == True` remain enforced. `Settings.assets == ("*",)` scans only markets with explicit structured asset metadata; a configured symbol tuple narrows that set. Titles are never used to infer assets.
- **No Live Execution Path**: `VenueAdapter` and `PredictFunReadOnlyAdapter` contain zero signing, wallet, order-submission, cancellation, or fund-movement code. Live mode means read-only market data; Dry Run means paper simulation against live books.
- **Risk Fail-Closed Behavior** (`northline/risk.py`): finite Decimal limits, bankroll/opportunity/market/concurrent/unhedged checks, a latched kill switch, and synchronized paper risk-state updates. These checks are not a live-order reservation mechanism.
- **Shared YES-Indexed Order Book** (`northline/orderbook.py`): Stores indexSet 1 (`YES`) only and derives `NO` by exact `Decimal` complement (`NO_ask = 1 - YES_bid`, `NO_bid = 1 - YES_ask`), enforcing `YES + NO == 1`, rejecting crossed/stale/precision-violating books, treating WS updates as full snapshots, and excluding `settlementsPending` depth.
- **Exact Fee Engine** (`northline/fees.py`): Maker = 0; taker `fee = (effective_bps / 10000) * min(price, 1 - price) * shares`. BUY fees deduct **shares** (conservative ceiling rounding); SELL fees deduct **collateral**. Only verified referral discounts apply.
- **Worst-Case Scenario Proof** (`northline/scenarios.py`): Exact `Decimal` payout across every valid settlement scenario with **zero double-counting** of share-deducted BUY fees. Verified arbitrage strictly requires `guaranteed_profit > 0` and deterministic `settlement_confidence == 1.0`.
- **Title-Free Canonical Relationship Prover** (`northline/relationships.py`): Compares structured oracle, feed ID, aggregation, tie-break, void policy, observation window, and thresholds only. Free-text titles are ignored. AI proposals are quarantined and never approve arbitrage.
- **Two-Phase Strategies A–E** (`northline/strategies/`): Logical Implication, Exhaustive Rebalancing (Long + Short bundles), Related-Market UP/DOWN Complement, Cross-Expiration Monotonic Touch, and Same-Market Integrity Monitoring.
- **Tamper-Evident Audit Ledger** (`northline/ledger.py`): Append-only SHA-256 hash-chained SQLite ledger (`init`, `verify`, `reset`).

## Quick Start (Windows PowerShell / Linux / macOS)

```powershell
# Inside extracted northline-2.0 directory
python -m venv .venv
.\.venv\Scripts\Activate.ps1    # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pip install -e .                # Optional; pyproject.toml + conftest.py already configure pythonpath

# Run full test suite (uvloop is automatically skipped on Windows)
pytest -q

# Run offline automated BNB scenario suite
python -m northline run-sim --in-memory

# Verify / init / reset ledger
python -m northline init-ledger
python -m northline verify-ledger

# Launch multipage Streamlit dashboard (localhost-only: http://127.0.0.1:8501)
streamlit run streamlit_app.py --server.address=127.0.0.1 --server.port=8501
# Or on Windows: double-click start_dashboard_local.bat
```

## Multipage Dashboard & Deployment

- **Pages (`app_pages/`):** `Overview`, `Opportunities` (with right-side trade inspection drawer), `Markets` (with interactive order-book depth ladder), `Risk` (exposure & circuit breakers), and `Audit ledger` (filterable SHA-256 chain with CSV/JSONL export).
- **Cloud & OIDC Login:** See `DEPLOYMENT.md` and `.streamlit/secrets.toml.example` for Streamlit Community Cloud setup with OpenID Connect (`st.login()`) and `PREDICT_FUN_API_KEY`.

## Read-Only Predict.fun Data

Set `PREDICT_FUN_API_KEY` in deployment secrets or the environment for authorized Mainnet reads. The dashboard also supports a masked, session-only **read-only** API key. This key is not wallet authorization or signing material. Confirm `rest_base_url`, `ws_url`, `markets_path`, and `orderbook_path_template` against the current Predict.fun developer documentation before using live data. Testnet REST reads may be keyless; Mainnet credentials are not forwarded to Testnet.

## Guarded Live-Execution Policy

Live orders are **not implemented** and cannot be enabled in this build. Any future implementation must keep execution disabled by default, require authenticated operator authorization plus a separate non-URL per-session confirmation and deployment live-enable flag, disclose all limits/assumptions before confirmation, and fail closed on unknown state. It must use an isolated, narrowly scoped signer and add atomic risk reservation, order-count/notional bounds, immediate book/fee/market revalidation, an operational kill switch, secret-safe audit records, lifecycle tests, and safe Testnet validation. See [RISK_CONTROLS.md](RISK_CONTROLS.md) for research-informed controls and the implementation boundary.
