# Market-data and market-maker design inspirations

This note records design ideas adopted from public projects without importing their trading behavior.

## Predict.fun SDK

The optional `predict-fun-sdk` extra installs the official Python package:

```bash
pip install -e '.[predict-fun-sdk]'
```

The package is named `predict-sdk` on PyPI. It exposes a typed `Book` shape with a market ID, venue update timestamp, and bid/ask price-quantity levels. It is primarily a protocol/order-building SDK, not a REST market-directory client. Its broader surface includes signing and transaction/approval functionality, so Northline does not import or call it in the scanner path. The read-only REST adapter remains responsible for market discovery and order-book reads; Northline's Decimal-based `OrderBook` remains canonical for scoring.

Reference: [PredictDotFun/sdk-python](https://github.com/PredictDotFun/sdk-python), especially its [order-book types](https://github.com/PredictDotFun/sdk-python/blob/main/src/predict_sdk/types.py) and [README](https://github.com/PredictDotFun/sdk-python/blob/main/README.md).

## Market-maker monitoring patterns

Predict.fun market-maker repositories describe continuously rechecking book state, recognizing stale quotes, and reacting when displayed depth changes. Northline borrows only the observation discipline:

- refresh and validate snapshots instead of treating a previous book as current;
- expose missing, stale, crossed, or malformed books as diagnostics rather than scoring them;
- keep spread and depth measurements based on visible levels and label them as observations, not fill promises.

Northline does **not** place or refresh quotes, cancel orders, track inventory, simulate fills, or make directional price adjustments. Example adjacent projects include [ccjingeth/predict-fun-marketmaker](https://github.com/ccjingeth/predict-fun-marketmaker) and [Polytutor-AI-Labs/predictfun-market-maker-trading-bot](https://github.com/Polytutor-AI-Labs/predictfun-market-maker-trading-bot).

## Hummingbot-inspired operational hygiene

[Hummingbot](https://github.com/hummingbot/hummingbot) separates exchange connectors from order-book tracking and records snapshot/update timing and processing latency. The relevant read-only ideas are:

- keep venue transport behind an adapter interface;
- monitor feed latency and retry activity independently from market-quality scores;
- distinguish an incomplete or unhealthy data feed from a low-quality market.

Northline already has a venue adapter, freshness/integrity checks, and request counters. The Market Hunter overview now surfaces live fetch duration, request count, retries, and the last request latency as **feed-health diagnostics**, not as score inputs. It continues to use bounded REST snapshot polling rather than adopting a trading engine or exchange order-book tracker.

## Guardrails retained

- Scores remain non-directional and are based on spread, two-sided visible depth, and freshness.
- No fair-value, prediction, execution-quality guarantee, profit estimate, or buy/sell recommendation is produced.
- External venue access remains read-only. Never wire SDK order builders, signatures, approvals, or trading endpoints into this product without a separate explicit product and security decision.
