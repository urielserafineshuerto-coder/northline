# Deployment — Northline Market Hunter

Northline is a read-only Predict.fun market-quality scanner. It scores spread, visible two-sided depth, and freshness. It has no order placement, cancellation, wallet signing, paper fill, bankroll, or profit-reporting path.

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate                  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
streamlit run streamlit_app.py --server.address=127.0.0.1 --server.port=8501
```

The app launches in offline Replay mode. Select **Live read-only** in the sidebar to fetch market listings and orderbooks. Testnet REST may be keyless. Mainnet reads require `PREDICT_FUN_API_KEY` in environment variables or a deployment secret. A masked session-only key may also be used. The key is read-only; it is never treated as wallet authorization.

## Streamlit Community Cloud

1. Deploy this repository and install the dependencies from `requirements.txt` or `pyproject.toml`.
2. Add a `PREDICT_FUN_API_KEY` secret only if Mainnet read access is required.
3. Configure OIDC only if the deployment requires login; the app's read-only controls do not depend on identity for trade permissions because no trading interface exists.

## Operational notes

- REST host selection is allowlisted to Predict.fun Mainnet/Testnet.
- Market discovery uses cursor pagination; books are fetched in batches of at most 100 IDs.
- The hunter requests up to 10,000 markets by default. Coverage is based on books that produce valid quality signals, so stale, crossed, malformed, or missing snapshots, and a truncated directory, are reflected as incomplete coverage.
- The adapter rate-limits requests, so full-universe scans can take longer than the configured watch interval.
- Replay data is synthetic and clearly labeled. It never contacts the venue.
- Quality scores describe observed book conditions only. They are not forecasts, recommendations, or guarantees that visible depth will fill.
