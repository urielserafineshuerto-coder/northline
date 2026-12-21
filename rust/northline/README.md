# Northline Rust scanner core

This crate ports the offline market-quality scoring core to Rust. It uses only the standard library and checked 18-place fixed-point arithmetic.

## Run

From the repository root, with Rust/Cargo installed:

```bash
cargo test --workspace
cargo run -p northline-rs -- demo
```

`demo` emits deterministic JSON from in-memory fixtures. It performs no network requests. The library entry point is `northline_rs::scan_snapshot`, which accepts already-parsed `Market` and `OrderBook` snapshots plus `ScannerConfig` and returns ranked signals, data-quality alerts, and coverage diagnostics. Decimal output is encoded as strings to avoid float round-off.

The scanner carries over the Python defaults and recent improvements: explicit active/open state, structured-asset-only identity, bounded market and cycle limits, rotating selection, complete-book validation, crossed/stale/malformed-book exclusion, spread/depth/freshness scoring with breakdown, independent criteria failures, and coverage reporting.

This is currently a **Rust scanner core**, not a complete replacement for the integrated Python app. The Python REST adapter and Streamlit UI remain active. The Rust crate intentionally contains no REST client, credentials, signing, wallet, order placement, cancellation, or funds movement. A read-only transport and UI bridge require a separate, verified design and must not make requests implicitly.
