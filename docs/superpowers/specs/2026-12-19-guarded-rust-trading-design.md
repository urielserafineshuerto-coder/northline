# Guarded Rust Trading System — Design

**Status:** Proposed; awaiting user approval before implementation.

## Intent

Design an automated Predict.fun trading system that replaces the current Python scanner/execution core with Rust, using the user's selected Tier 1 and Tier 2 strategy scope from the Drive document. The immediate goal is a testable, fail-closed system—not a claim that the strategy is low-risk or profitable. The user has no API key yet; development and verification must therefore remain offline or use explicitly configured Testnet fixtures, with no Mainnet calls during implementation.

## User decisions captured

- Automated strategy (not per-order manual confirmation).
- Strategy scope: Drive document Tiers 1 and 2.
- Architecture: full Rust rewrite of scanner, strategy, risk, market-data state, and execution core.
- Initial proposed canary caps approved by the user: 1% of configured risk capital per market; 3% per correlated cluster; 30% concurrent exposure; halt new entries at -2.5% daily loss or -5% rolling seven-day loss. These are configurable starting values, not validated safety or return guarantees.

## Goals

- Preserve structured Predict.fun market identity and protocol metadata through a Rust catalog and market-data pipeline.
- Define Tier 1 post-event/mechanically verifiable and Tier 2 deterministic hard-bound candidate rules, but fail closed until a market class has an approved rule definition and authoritative source adapter.
- Use the spread, two-sided visible-depth, and freshness criteria only as market-quality preconditions—not as a direction, probability, fair-value estimate, or standalone order trigger.
- Provide protocol-specific order validation/routing for LEGACY and PREDICT markets, with independently verified EIP-712 domains and test vectors.
- Enforce account-wide, market, correlated-cluster, and drawdown limits before any live order can be submitted.
- Keep Mainnet submission opt-in, disabled by default, and impossible to activate with read-only credentials alone.

## Non-goals and exclusions

- No claim of low risk, positive expected value, calibrated win probability, profitability, or guaranteed outcome.
- No LLM-based live trigger, title-based asset/relationship inference, or strategy inference from quality score.
- No private key, API key, JWT, or seed stored in source, config files, logs, browser state, or chat.
- No deposits, withdrawals, token approvals, splits, merges, redemptions, or other Gateway fund-moving transactions in the first release. Gateway lifecycle support is deferred until the ABI, nonce serialization, and authorization model are independently verified and separately approved.
- No automatic liquidation of filled positions on a risk halt. The first-release halt enters `CANCEL_ONLY`, attempts cancellation of open orders, and blocks new exposure; position handling remains an explicit operator decision.
- No production deployment or live order submission as part of implementation/testing.

## Approaches considered

1. **Full Rust core (selected by user).** Rewrite discovery, market-data state, Tier 1/2 strategy, risk, protocol order construction, and execution in Rust. Keep the existing Streamlit UI as a read-only presentation/telemetry layer during the migration. This matches the user's choice and creates a consistent typed boundary, but has the highest migration and protocol-verification cost.
2. **Separate Rust executor behind the Python scanner.** Better isolates signing and order placement, with a smaller rewrite, but does not match the user's selection for a full Rust core and requires a stable inter-process contract.
3. **Python in-process executor.** Lowest initial integration cost, but combines the existing read-only scanner with strategy secrets and order-write code; rejected because it increases the impact of a scanner/UI defect.

## Proposed architecture

- `predict-router/` Rust workspace/crate owns: configuration validation; structured catalog; REST rate limiting; REST/WebSocket book ingestion; full-snapshot state machine; `settlementsPending` subtraction and integer complement math; strategy eligibility; risk and reservation ledger; LEGACY/PREDICT request validation; signing-provider interface; order router; and audit events.
- The existing Streamlit app remains presentation-only during the first migration, consuming sanitized read-only status and signal data from the Rust core. It must not receive a signer, API secret, or order-submit control.
- A strategy module emits a typed `OrderIntent` only after a deterministic Tier 1/2 rule and market-data checks pass. The risk engine independently approves or denies each intent. The protocol router accepts only an approved intent and a market's structured protocol metadata.
- Signing is behind an interface to a separate local signer/HSM process. The Rust strategy/router process never reads a raw private key. Mainnet read API credentials and the signing identity are separate controls.
- Config defaults: `LIVE_TRADING_ENABLED=false`; no implicit network activity from imports, replay, dashboard start, or tests; unknown protocol, rule, feed, account balance, risk state, or market metadata blocks submission.

## Pack-inspired Rust adaptations

The supplied Python patches are design input only. Their graph/cache, scan-priority, and price-history ideas are carried into the Rust core; their A–E arbitrage `Opportunity`, size ladder, and guaranteed-profit UI are not. This keeps the selected Tier 1/2 strategy separate from an unapproved arbitrage model.

- **Structured relationship graph:** build verified identical/complement edges once per catalog cycle from structured canonical fields, market rules, source IDs, and protocol metadata; titles remain display-only. Cache keys include a fingerprint of all proof-relevant fields, not only market IDs, so an in-place metadata/rules change invalidates the cached graph. A 30-second TTL is the proposed default. Graph edges inform strategy context or cluster grouping but never independently trigger an order.
- **Urgent plus fair rotating scans:** prioritize bounded sets of recently validated Tier 1/2 source triggers, near-expiry markets, and graph-linked markets (proposed `urgent_tte_threshold_s=1800`, `urgent_quota=25`), then fill remaining slots from the rotating eligible universe. Use one cycle timestamp for TTE calculations, structured timestamps only, stable de-duplication, and aging/rotation within priority classes so persistently hot IDs cannot starve the rest of the universe. Keep full-universe scanning as the default when no slice is configured.
- **Hot-ID tracking:** maintain a bounded TTL/recency structure for recently triggered or reviewed market IDs, not a profit-ranked opportunity set. Expire old entries deterministically; do not evict IDs by arbitrary set iteration order. Report hot IDs considered and graph-linked markets in scan diagnostics.
- **Read-only price history/heartbeat:** retain bounded session history (proposed 480 samples per market) with UTC timestamp, market ID, midpoint, best bid/ask, spread, venue/receive timestamps, and structured market metadata. The Streamlit presentation may show a bid/ask envelope, age/staleness state, and sample-by-scan history, clearly labeled as polling history rather than continuous WebSocket data. This chart is observation only: no direction label, forecast, execution claim, or order control.
- **No size ladder in this adaptation:** size ladders and `guaranteed_profit`/`net_edge_bps` displays belong to the supplied arbitrage-opportunity model and are excluded from the selected Tier 1/2 interface until separately specified and approved.

## Tier 1/2 strategy boundary

- **Tier 1 candidate:** event is over and an authoritative, deterministic source confirms the exact market outcome; the market rules have an explicit, unambiguous cutoff and source; no dispute, feed-health issue, or unresolved exception is present.
- **Tier 2 candidate:** an explicitly configured deterministic hard-bound rule says the outcome is procedurally/physically bounded before the defined deadline, and an authoritative source verifies each input. Free-text intuition is not enough.
- The strategy must use structured category, market, protocol, source IDs, resolution provider, and cutoff metadata. Titles/descriptions may be displayed but cannot decide eligibility.
- Each category requires a signed-off rule bundle: source identity, freshness threshold, confirmation logic, market-rule mapping, entry price limit, order type, expiry, exit/cancel behavior, and failure behavior. The Drive document does not fully specify those machine-executable details, so no Tier 1/2 live orders are eligible until the bundle exists and passes fixture tests.
- Proposed initial execution restriction: post-only GTD limit orders only; IOC/FOK, taker sweeps, and unbounded retry loops are disabled in the first release. This is a conservative design call, not a claim that maker orders are safe or profitable.
- Previously added market-quality criteria (spread <= 0.10, thinner-side visible depth >= $100 over configured levels, and freshness <= 2500 ms) can veto an otherwise eligible live intent. Passing those checks never creates an intent by itself. Replay/shadow may evaluate the same strategy and criteria using recorded/test data but can never submit orders.

## Risk controls

- The risk base is the lesser of operator-configured strategy capital and venue-reported available collateral, and the system fails closed if either source is missing or inconsistent. No leverage or borrowing is enabled.
- Enforce user-approved initial caps: 1% of risk base per market; 3% per correlated cluster; 30% aggregate concurrent exposure. Correlation keys use structured series/event, resolution-provider, price-feed-provider, and collateral-pool metadata; if correlation cannot be classified, group conservatively or block the order.
- Track realized and marked exposure/loss with exact fixed-point/decimal arithmetic; reject non-finite, stale, or mismatched data. Loss stops are -2.5% for the UTC day and -5% over a rolling seven-day window. A breach transitions to `CANCEL_ONLY`, attempts to cancel open orders, and requires operator review before resuming.
- Reserve funds atomically across all markets, include protocol fees and a configurable safety buffer, and reconcile reservations against venue state after startup/reconnect. Unknown balance or reservation state blocks new orders.
- Any stale/crossed/malformed book, broken WebSocket epoch, unverified source, rule ambiguity, unexpected protocol field, 429 exhaustion, signer mismatch, or failed reconciliation blocks new orders and raises an auditable alert.
- Hard cap values remain configuration-validated and visible in status output. Relaxing caps requires an explicit config change; no strategy code may bypass the risk engine.

## Protocol and data correctness requirements

- Verify each LEGACY/PREDICT EIP-712 domain, order struct, endpoint payload, fee behavior, minimum order size, precision, and GTD restrictions against current official schemas/SDK sources before encoding it. Do not ship the sample's hard-coded domain or claim its hash vector is official until verified.
- Keep order IDs as strings or checked wide integers; perform price, amount, complement, and depth arithmetic without floating point. Validate precision bounds before exponent/subtraction; reject out-of-range prices and amounts.
- Correctly subtract pending settlement quantities by price level, reject underflow/duplicate ambiguity, and replace local state atomically from each full WebSocket snapshot.
- Reconnect flow fences prior-connection frames, obtains a fresh REST snapshot, reconciles open orders/balances, and only then returns to `LIVE` state. WebSocket compression, heartbeat, frame size, subscription limits, and reconnect behavior require tests against official protocol specifications.
- Rate limits use separate, correct fixed-window/token-bucket controls for route classes and order POST rates; consume venue `RateLimit-*` headers and reserve capacity for cancellation and reconciliation. A 429 or exhausted budget blocks order creation.

## Rollout and live-enable gates

1. **Offline implementation:** deterministic fixtures, arithmetic/property tests, protocol serialization vectors, no venue writes, and strategy rules disabled by default.
2. **Replay/backtest:** use timestamped full-book snapshots and source fixtures; account for visible depth and fees without assuming fills. Report rule coverage, missed/ambiguous cases, and all failure states; do not infer profitability from replay.
3. **Testnet integration:** use a dedicated test wallet and Testnet credentials/secrets outside chat. Verify both protocol serializers, order create/cancel/reconciliation, rate limits, reconnects, and risk brakes with mocked/recorded failure cases. Never forward Mainnet credentials to Testnet.
4. **Mainnet shadow:** read-only feed and external source checks with order submission hard-mocked. Duration and acceptance thresholds must be explicitly approved before moving forward; proposed floor is 30 days with no unresolved book/order/balance desynchronization.
5. **Canary live:** separate deployment approval required; explicit `LIVE_TRADING_ENABLED=true`, signer availability, read API key, verified strategy rule bundle, fresh account/balance reconciliation, and all caps loaded. Start at the approved 1%/3%/30% caps. Kill switch and cancel-only path must be exercised before the first order. This design does not authorize an actual live order or credential use.

## Verification expectations

- Rust: `cargo fmt --check`, `cargo clippy --all-targets --all-features -- -D warnings`, and `cargo test --workspace` with no Mainnet network access.
- Python during migration: existing full `pytest` suite, deterministic simulation, compilation, dependency checks, and dashboard smoke tests.
- Add property tests for book arithmetic, exposure accounting, precision boundaries, duplicate/pending settlement levels, and reconnect fencing; golden vectors must come from verified official sources.
- Review the complete project diff against the already-dirty worktree; do not stage, reset, restore, or overwrite unrelated changes.

## Open design decisions / blockers

- Identify which Tier 1 and Tier 2 market classes launch first and the authoritative feed/source for each. No source adapters are implicitly trusted from the Drive document.
- Approve exact category-specific entry price ceilings, fee handling, expiry, and cancellation/exit semantics. The Drive document's example prices and projected returns are not treated as validated defaults.
- Confirm the operator's risk-capital measurement source and whether unavailable/unreconciled collateral should block all orders (proposed: yes).
- Confirm the required Mainnet-shadow duration and measurable acceptance criteria (proposed: 30 days and zero unresolved state desynchronizations).
- Decide whether post-only GTD only is acceptable for the initial canary (proposed: yes; no takers/IOC/FOK).
- Resolve the conflicting execution scope: the supplied patch says paper-only is locked, while the earlier selected Rust design allows a future gated live phase. Until explicitly resolved, implementation and verification remain offline/paper/shadow-only; no Mainnet order submission is implemented or enabled.
- Define how the supplied hard gates `min_net_edge_bps >= 100` and `settlement_confidence == 1.0` map to Tier 1/2 intents. Do not relax either value; the current Tier 1/2 outline has no validated edge estimator or scenario-confidence calculation, so these gates remain fail-closed until a deterministic, typed definition is approved.

## Builder self-check

No independent builder-review tool is available in this session, so this draft was checked against the current repository and the user's decisions. Important gap identified: the supplied Rust skeleton is incomplete and contains unverified protocol/rate-limit/book-arithmetic assumptions; implementation must verify and test each before treating any module as ready.
