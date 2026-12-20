# Northline Market Hunter — Project Policy

Northline is a **read-only Predict.fun market-quality scanner**. Its purpose is to rank current books by spread, visible two-sided depth, and freshness. It does not estimate fair value, predict outcomes, recommend a direction, simulate a fill, or submit an order.

## Product and execution boundary

- The only venue is Predict.fun. Market discovery accepts only active markets with explicit structured asset metadata; titles are display-only and must never identify an asset or prove market relationships.
- Live mode is read-only. There is no wallet, signer, order placement, cancellation, funds movement, or paper-fill path in the market hunter. Do not reintroduce arbitrage strategies, trade candidates, guaranteed-profit labels, or P&L claims.
- Quality score is descriptive, not predictive or a recommendation. Keep its inputs/weights explainable and expose spread, visible depth, freshness, and data-quality alerts separately.
- Replay/demo data must be deterministic enough for tests and must not be represented as live data.

## Data, safety, and credentials

- Keep requests on allowlisted Predict.fun HTTPS hosts, use documented routes, bounded cursor pagination and batches of at most 100 book IDs, timeouts, conservative retry/backoff, and rate limits.
- Mainnet reads require the configured read-only API key in an environment/deployment secret. Never log, persist, expose in a URL, or include credentials in analytics. Do not forward Mainnet credentials to Testnet.
- Read-only Testnet REST may be keyless where documented. Never make a live request in a test or as an implicit side effect of import, replay, or dashboard startup.
- Treat each order book as a complete snapshot. Reject malformed, crossed, missing-timestamp, or stale books from scored results; surface a diagnostic alert. Do not merge stale deltas or invent liquidity.
- Use `Decimal` for prices, depth notionals, spread, and score components. Do not turn depth imbalance into an implied buy/sell signal.

## Verification

Before finishing code changes, run the full test suite, `python -m northline run-sim --in-memory`, ledger verification if the ledger feature is touched, compilation, dependency checks, and `git diff --check`. Never claim a live connection or venue readiness without an explicitly authorized, safe read-only check. Do not weaken tests or silently change the product back into a trading system.
