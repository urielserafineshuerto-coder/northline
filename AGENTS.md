# AGENTS.md — Northline 2.0 Project Policy

**Revision:** 2026-12-19 (owner-authorized replacement; structured multi-asset scope)

Northline is a structured multi-asset Predict.fun market scanner and execution system. Correctness, capital protection, and an explicit operator decision take precedence over automation convenience. Live execution may be developed for future use, but it is disabled by default and must satisfy the controls below before any order can be submitted.

## 1. Venue, Asset, and Execution Modes

- **Asset scope:** `Settings.assets == ("*",)` means scan any Predict.fun market with a valid, explicitly structured asset symbol; a configured symbol tuple is an optional narrower allowlist. Never infer assets from titles or free text. Do not add venues.
- **Venue scope:** `Settings.allowed_venue` remains exactly `"predict.fun"`. Do not add other venues.
- **Default mode:** replay/paper mode is the default. Live order execution must be disabled unless the operator explicitly enables it for the current authenticated session and the live-trading environment flag is enabled.
- **No implicit enablement:** entering an API key, selecting Live Read-Only, starting the dashboard, loading a saved URL, or refreshing a page must never enable live execution. Live Dry Run remains non-writing.
- **Explicit confirmation:** before each live session begins, show the venue, configured asset scope, bankroll, per-trade limits, fee/slippage assumptions, and kill-switch state. Require a separate, non-query-string confirmation. The live-enable state expires when the session ends or configuration changes.
- **Kill switch:** provide an immediate control that blocks new orders, stops automated strategies, and visibly reports any outstanding order state. The system must fail closed if its state is unknown.
- **Trading API scope:** order creation and cancellation may only be added behind the above controls, authenticated-user authorization, test coverage, and an explicit operator action. No background execution is permitted while live enablement is absent.

## 2. Credentials and Signing

- Never commit, log, print, expose in a URL, or persist credentials in the ledger, snapshots, analytics, or browser query parameters.
- Mainnet API keys, wallet JWTs, and signing access must come from deployment secrets or an approved isolated signing service. Do not ask users to paste private keys into the dashboard or chat. Do not store raw private keys in app/session state.
- The web UI may accept a masked **read-only API key** into per-session server memory, but it must not be treated as wallet authorization or signing material. Clear it on request and never cache live responses keyed by the raw secret.
- Do not forward Mainnet credentials to Testnet. Use the venue's documented authentication rules for each network.
- A signing integration must be isolated behind a narrow interface with allowlisted Predict.fun endpoints, strict request schemas, authenticated operator identity, audit logging that excludes secrets, replay protection, and independent tests. Do not implement a generic arbitrary-transaction or arbitrary-URL signer.

## 3. Profitability and Financial Invariants

- Use `decimal.Decimal` for every price, fee, quantity, cost, payoff, buffer, and risk calculation. Never use binary floating point for financial logic.
- Maintain canonical YES books and exact Decimal complements: `NO_ask = 1 - YES_bid`; `NO_bid = 1 - YES_ask` at market precision.
- Treat every order-book message as a complete snapshot. Never merge stale deltas. Exclude `settlementsPending` from executable depth and never invent liquidity or assume passive fills.
- Use the market's current `feeRateBps` and exact Predict.fun fee treatment. Unknown or invalid fee data blocks both live and paper eligibility. Referral discounts may only be applied when verified.
- A live order candidate must be proven across every valid settlement scenario and remain strictly profitable after fees, slippage, safety buffers, and execution-size/depth checks. Settlement confidence must be exactly `Decimal("1.0")`.
- Keep the minimum net guaranteed ROI at **100 bps (1%)** and the existing minimum guaranteed dollar-profit floor. Do not weaken either floor through UI, config, API, or test fixtures.
- Revalidate the complete current book, market status, fee rate, precision, and size immediately before any live submission. Reject stale, partial, crossed, uncertain, or unsupported data.
- No AI or language-model proposal may approve an arbitrage, override risk limits, or set settlement confidence to 1.0.

## 4. Risk Controls

- Preserve existing `RiskManager` limits. A live mode must additionally enforce the configured bankroll, per-opportunity, per-market, concurrent-exposure, unhedged-exposure, daily-loss, and drawdown limits before submission.
- Check risk limits atomically immediately before submission; do not rely on UI-side checks alone.
- Enforce a hard per-order notional ceiling and maximum order count per scan. Rate-limit and timeout behavior must fail closed.
- Stop new orders on any failed fee lookup, malformed API response, stale book, rejected order, authentication error, unexpected response, risk-check failure, or kill-switch activation.
- Never claim a guaranteed realized profit. “Guaranteed” describes the modeled worst-case bundle at observed depth; actual fills, latency, settlement, and venue availability remain uncertain.

## 5. API and Network Discipline

- Keep all requests on allowlisted Predict.fun HTTPS hosts. Authenticated requests must reject redirects and must not put secrets in query strings.
- Use documented API paths and schemas, bounded cursor pagination, bounded batch sizes, conservative retry/backoff, request timeouts, and rate-limit headers.
- Read-only Testnet checks may be keyless where documented. Before considering a live deployment, validate market discovery and orderbook reads against the selected network without exposing credentials.
- Never use hardcoded market IDs. Never infer market identity or settlement relationships from titles. Use structured fields only: underlying, resolution source, tie-break rule, void policy, observation mode, window bounds, numeric thresholds, and other documented structured metadata.

## 6. Testing and Release Gates

- Never weaken tests, lower confidence, skip failures, loosen risk limits, or change production behavior solely to make tests pass.
- Keep `walk_multiple_sizes` bit-for-bit identical to `walk_order_book` across all result fields.
- Every live-order path must have tests proving: disabled-by-default behavior; failure when any required confirmation is absent; kill-switch enforcement; risk-limit enforcement; accurate fee/depth math; no secret leakage; no request to an unallowlisted host; and no live request during dry-run tests.
- Test the entire order lifecycle using mocks, then Testnet with an isolated signer and tightly bounded test funds where available. Never run a Mainnet write test as an ordinary unit/integration test.
- Do not claim live connectivity or readiness until a safe, read-only check has succeeded with the selected deployment configuration.
- Before finishing code changes, run the full test suite, `python -m northline run-sim --in-memory`, ledger verification, dependency checks, compilation, and `git diff --check`. Confirm `ledger_verify.ok` is true.
- Use the repository's local virtual environment when present; otherwise clearly report the interpreter used. Keep `uvloop` guarded with `sys_platform != "win32"`. Never use `.__dict__` on `slots=True` dataclasses.

## 7. Sequential Audit Layers

When asked to debug step-by-step, review one layer at a time, add regression tests for defects, and pass the full suite before advancing:

1. Automated Discovery & Lifecycle (`northline/discovery.py`, `northline/adapters/predict_fun.py`, `northline/config.py`)
2. Market Data Normalization (`northline/orderbook.py`)
3. Canonical Model & Relationship Prover (`northline/canonical.py`, `northline/relationships.py`)
4. Strategy Modules A–E (`northline/strategies/`)
5. Depth-Aware Execution Calculator (`northline/execution.py`)
6. Exact Fee Engine (`northline/fees.py`)
7. Scenario-Based Worst-Case Profit Engine (`northline/scenarios.py`)
8. Optimal Position Sizing (`northline/sizing.py`)
9. Execution Risk & Paper Simulator (`northline/simulator.py`)
10. Capital, Risk & Portfolio Controls (`northline/risk.py`)
11. Ranking, Classification & Lifecycle (`northline/ranking.py`)
12. Event-Driven Architecture & Concurrency (`northline/engine.py`)
13. Observability, Audit Ledger & Telemetry (`northline/ledger.py`, `northline/telemetry.py`, `northline/cli.py`)
14. Historical Store, Causal Replay & Benchmarks (`northline/backtest.py`, `tests/test_properties.py`, `tests/test_benchmarks.py`)
