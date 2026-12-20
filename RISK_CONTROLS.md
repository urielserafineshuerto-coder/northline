# Risk-management controls and current implementation boundary

**Scope:** Structured-asset markets on Predict.fun only. This is engineering guidance, not legal advice or a claim of regulatory compliance. No jurisdiction-specific assessment has been performed.

## Research basis

- The Futures Industry Association's automated-trading risk-controls paper recommends pre-trade order-size controls, controls that consider working orders together with positions, price-tolerance checks, market-data reasonability checks, and kill switches: [FIA, Automated Trading Risk Controls](https://www.fia.org/sites/default/files/2024-07/FIA_WP_AUTOMATED%20TRADING%20RISK%20CONTROLS_FINAL_0.pdf).
- FINRA's 2025 market-access discussion describes hard pre-trade order limits, capital thresholds, duplicate/erroneous-order controls, and controls across order flow: [FINRA, Market Access Rule](https://www.finra.org/rules-guidance/guidance/reports/2025-finra-annual-regulatory-oversight-report/market-access-rule). Applicability of U.S. securities rules to this venue and user has not been assessed.
- Predict.fun's developer documentation describes order signing/submission, current market metadata and fee requirements, and network-specific API authentication: [Place orders](https://dev.predict.fun/trading/place-orders) and [API overview](https://dev.predict.fun/api). These endpoints must not be used for writes by the current application.

These sources inform prudent technical safeguards only; they do not establish that this application is legally compliant, that an opportunity is risk-free, or that any modeled profit will be realized.

## Current application state

- `Settings` hard-locks Predict.fun and `paper_only=True`. `assets=["*"]` accepts any market with explicit structured asset metadata; an explicit configured tuple narrows discovery. No asset is inferred from a title.
- Predict.fun integration is read-only. The application has no order submission/cancellation, wallet authorization, signing, or fund movement path. “Live” is read-only data; “Live Dry Run” is paper simulation.
- Existing Decimal profitability thresholds, observed executable-depth checks, exact fee logic, and configured paper risk limits remain in place. The risk manager now validates unhedged notional when supplied, rejects invalid market IDs and fill attempts that fail its limits, synchronizes state updates, and exposes a latched kill-switch operation for its in-process risk state.
- That in-process paper risk manager is **not** an atomic live-order reservation service. The dashboard's kill state is not a live venue kill switch because there is no live order path. Do not describe the current build as live-ready or protected by an operational venue kill switch.
- Read-only API credentials are not wallet/signing authorization. Never place credentials in URLs, logs, analytics, audit events, or browser query parameters; never request raw private keys in the UI or chat.

## Required before any future live order implementation

1. Keep execution off by default behind both a deployment live-enable flag and an authenticated operator's separate per-session, non-query-string confirmation. Expire enablement on session end and configuration change. API-key presence, refresh, startup, URL state, and dry-run must never enable writes.
2. Before confirmation, display venue and configured asset scope, bankroll, per-order/per-market/concurrent/unhedged caps, loss/drawdown limits, fee and slippage assumptions, and kill-switch/outstanding-order state. Unknown state blocks trading.
3. Isolate signing behind an approved signer with a narrow Predict.fun-only API, strict schemas, endpoint allowlists, authenticated operator identity, replay protection, and secret-free audit logging. Never expose raw keys to browser/session state or implement arbitrary transaction signing.
4. Revalidate the complete, current market status, canonical book, fee rate, precision, executable depth, size, settlement proof, and expected net profit immediately before submission. Reject stale, partial, crossed, malformed, unsupported, or uncertain data. Preserve Decimal financial arithmetic, confidence exactly `Decimal("1.0")`, the 100-bps net ROI floor, and the existing dollar-profit floor.
5. Add a hard order-notional ceiling, per-scan order-count limit, duplicate-order protection, rate limits, bounded retries/timeouts, and atomic risk reservations that aggregate open orders with current positions. Any failed check, API/auth error, rejected/ambiguous order, or unknown outstanding-order/kill-switch state stops new orders.
6. Provide an immediate operational kill switch that prevents new orders, stops strategies, and reports outstanding orders; define and test cancellation/reconciliation behavior rather than assuming cancellation succeeded.
7. Cover disabled-by-default, absent confirmation/authorization/flag, each risk cap, kill switch, fee/depth arithmetic, secret leakage, host allowlisting, ambiguous responses, complete order lifecycle, and dry-run zero-write behavior with mocks. Perform only safe read checks before a tightly bounded Testnet lifecycle test with an isolated signer. Never run ordinary unit tests that write to Mainnet.

Any future execution work must also pass all project release gates in `AGENTS.md`. A policy document, UI label, or dry-run is not a substitute for implementing and independently testing those controls.
