# Northline 2.0 — Easy Access & Cloud Deployment Guide

The current Northline 2.0 application is **paper-only** (`paper_only = True`) and locked to **`predict.fun`**. By default, `assets = ["*"]` scans markets with explicit structured asset metadata; titles are never used to infer assets. The project policy permits a future guarded-live implementation, but no live order creation, cancellation, signing, or fund movement exists today. Live mode reads Predict.fun listings and order books only; Dry Run simulates fills and fees on paper. Do not treat API-key entry as trading authorization. See [RISK_CONTROLS.md](RISK_CONTROLS.md) for the guardrails required before any future live execution is considered.

---

## 1. One-Click Local Launch (Windows PC — Localhost Only)

Double-click **`start_dashboard_local.bat`** (or run `.\start_dashboard_local.ps1` in PowerShell).

- Automatically sets up `.venv` on first launch if needed.
- Binds strictly to **`127.0.0.1:8501`** (`--server.address=127.0.0.1`) so your dashboard is **never** exposed on your LAN or public IP.
- Open **http://127.0.0.1:8501** in your browser.

---

## 2. Enabling Live Read-Only Predict.fun Market Data

You can connect your read-only `PREDICT_FUN_API_KEY` in any of three ways:

1. **Sidebar session input (fastest for testing):** Open the dashboard and paste your key into **Live Predict.fun read-only feed -> Read-only API key (session only)** in the left sidebar. The dashboard **automatically switches** to **`Live Read-Only`** mode and loads live `https://api.predict.fun/v1` market listings and eligible order books into the **Live trading & orderbook** view. The key stays strictly in your current browser session memory (never written to disk, URLs, or `os.environ`).
2. **Local `.streamlit/secrets.toml`:** Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and set `PREDICT_FUN_API_KEY = "..."`.
3. **Environment variable:** Set `PREDICT_FUN_API_KEY` in your shell before launching.

> Before switching to `Live Read-Only`, confirm `rest_base_url`, `markets_path`, and `orderbook_path_template` in `config.default.toml` (or the sidebar **REST base URL** field) match the current Predict.fun developer documentation.

---

## 3. Deploying to Streamlit Community Cloud (with OIDC Login)

1. Push this directory to a **private GitHub repository** (`.gitignore` automatically excludes `.streamlit/secrets.toml`, `.venv/`, and `*.db`).
2. In [Streamlit Community Cloud](https://share.streamlit.io/), click **Create app**:
   - **Main file path:** `streamlit_app.py`
3. Open **App settings -> Secrets** and paste your configuration based on `.streamlit/secrets.toml.example`:

```toml
PREDICT_FUN_API_KEY = "your-predict-fun-read-only-api-key"

[auth]
redirect_uri = "https://your-app-name.streamlit.app/oauth2callback"
cookie_secret = "generate-a-random-32-byte-hex-secret"
client_id = "your-google-or-oidc-client-id"
client_secret = "your-google-or-oidc-client-secret"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

When `[auth]` is present in `st.secrets`, `streamlit_app.py` automatically enforces **OpenID Connect sign-in (`st.login()`)** before any dashboard page or market data renders.
