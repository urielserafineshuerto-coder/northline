# Read-Only Market Hunter Safety

Northline's market hunter ranks current Predict.fun order books by spread, visible depth, and freshness. It is not a trading system. The active application has no order, cancellation, signing, wallet, fund-movement, paper-fill, or P&L interface.

## Market-data controls

- Only allowlisted Predict.fun REST hosts and documented read routes are used.
- Live reads require explicit selection of Live Read-Only mode. Replay and app import do not make network requests.
- Market discovery is bounded and cursor-paginated. Orderbook batches are capped at 100 market IDs. Adapter timeouts, retries, and request pacing are enforced.
- Mainnet API keys are read-only and must come from environment/deployment secrets or masked session memory. Never expose keys in URLs, logs, ledgers, browser query parameters, or analytics. Do not forward Mainnet credentials to Testnet.
- The scanner uses only explicit structured asset metadata. Titles are never used to infer identity.
- Books are treated as complete snapshots. Crossed, malformed, stale, missing-timestamp, or mismatched market data cannot receive a scored signal; diagnostic alerts remain visible.

## Score interpretation

The score weights are fixed and inspectable: spread (40%), balanced visible depth on the thinner side (35%), and freshness (25%). Depth is counted only in the top configured levels and is capped at its target. A high score is descriptive, not predictive; it must never be converted into a buy/sell recommendation, fair-value claim, outcome confidence, profit estimate, or fill guarantee.

## Change gate

Any future request to add trading is a separate product and security review. It is not authorized by read-only keys, market-quality signals, replay mode, or this repository's current behavior. Keep all unit tests offline; never probe Mainnet writes.
