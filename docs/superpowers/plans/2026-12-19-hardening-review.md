# Existing Hardening Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close a focused input-validation gap in the current hardening patch, add regression coverage for fail-closed market pagination, and verify the complete Northline hardening changes.

**Architecture:** Keep changes localized to the existing REST/order-book adapter boundaries and their tests. Parse venue timestamps without lossy coercion; preserve the existing repeated-cursor guards and add direct regression tests. Review, but do not refactor, the already-tested sizing, strategy-disable, and session-only paper-risk paths.

**Tech Stack:** Python, `Decimal`, pytest, existing Northline CLI and package tooling.

**Spec:** `docs/superpowers/specs/2026-12-19-hardening-review-design.md`

## Global Constraints

- Preserve the venue lock to `predict.fun`, paper-only behavior, and the configured structured-asset policy.
- Keep `Decimal` arithmetic for prices, fees, sizing, and risk.
- Missing or invalid venue update timestamps must never make a book eligible as fresh.
- No live API calls, signing, order submission, cancellation, or fund movement.
- Preserve all pre-existing worktree changes; do not reset unrelated files or commit mixed existing changes.

## Review Focus

- Boolean, fractional, negative, non-finite, or non-numeric `updateTimestampMs` values: reject as `OrderBookError`; test in Task 1.
- A repeated pagination cursor: stop with `RuntimeError` rather than loop; test in Task 2.
- A cursor page containing only previously seen market IDs: stop with `RuntimeError`; test in Task 2.
- Missing or mismatched order-book response `marketId`: remain rejected; rerun existing `test_parser_rejects_missing_or_mismatched_response_market_id` in Task 1.
- Sizing at zero depth, cost caps, invalid Kelly fractions, and repeated paper fills: retain existing guards; rerun the current `tests/test_sizing.py`, `test_live_dry_run_risk_exposure_persists_when_manager_is_reused`, and `test_dry_run_reuses_one_paper_risk_manager_across_refreshes` in Task 3.

---

### Task 1: Validate Venue Update Timestamps

**Files:**
- Modify: `northline/orderbook.py`
- Test: `tests/test_orderbook.py`

**Interfaces:**
- `parse_orderbook(payload: dict[str, Any], market_id: int, decimal_precision: int = 3, strict_crossed_check: bool = True) -> OrderBook` remains the public parser.
- Add private `_parse_update_timestamp_ms(value: Any) -> int`; return `0` for missing/`None`, accept finite non-negative integral values, and raise `OrderBookError` for booleans, negative values, fractional values, non-finite values, or malformed text.

- [x] **Step 1: Add the failing parametrized test** `test_parse_orderbook_rejects_malformed_update_timestamp`

Use a valid book payload with `marketId=1`; parameterize `updateTimestampMs` as `True`, `-1`, `1.5`, `float("inf")`, and `"not-a-time"`. Assert `parse_orderbook(payload, 1)` raises `OrderBookError` mentioning the update timestamp.

- [x] **Step 2: Run the focused test and confirm it fails**

Run: `python -m pytest -q tests/test_orderbook.py::test_parse_orderbook_rejects_malformed_update_timestamp`
Expected before implementation: at least one invalid value is accepted or raises the wrong exception type.

- [x] **Step 3: Implement the private timestamp parser**

Parse through `Decimal(str(value))` after rejecting `bool`; require a finite, non-negative integral value before converting to `int`. Preserve `0` as the missing-timestamp sentinel so Strategy E and `Engine` continue to report/drop it as stale.

- [x] **Step 4: Run order-book and engine freshness tests**

Run: `python -m pytest -q tests/test_orderbook.py tests/test_engine_thresholds.py tests/test_strategies.py`
Expected: PASS, including missing, stale, and future source-timestamp cases.

### Task 2: Pin Pagination Loop Guards

**Files:**
- Test: `tests/test_dashboard.py`
- Modify production code only if either new regression test exposes a defect in `PredictFunReadOnlyAdapter.list_all_markets`.

**Interfaces:**
- `PredictFunReadOnlyAdapter._list_market_page(limit: int, cursor: str | None = None, status: str | None = "OPEN") -> tuple[list[dict[str, Any]], str | None]` supplies each page.
- `PredictFunReadOnlyAdapter.list_all_markets(*, max_markets: int = 1000, page_size: int = 100, force_refresh: bool = False) -> list[dict[str, Any]]` must terminate on repeated cursors and pages that add no new IDs.

- [x] **Step 1: Add `test_adapter_rejects_repeated_market_cursor`**

Stub `_list_market_page` to return a page with one new market and cursor `"repeat"`, then a second page with another market and the same cursor. Assert `list_all_markets(max_markets=10, page_size=1)` raises `RuntimeError` matching `repeated cursor` and makes exactly two page calls.

- [x] **Step 2: Add `test_adapter_rejects_duplicate_only_page_with_next_cursor`**

Stub the first page as `([{ "id": 1 }], "next")` and the second as `([{ "id": 1 }], "later")`. Assert the second page raises `RuntimeError` matching `no new market IDs` and exactly two page calls are made.

- [x] **Step 3: Run pagination tests**

Run: `python -m pytest -q tests/test_dashboard.py -k 'cursor or paginates'`
Expected: PASS; no request loop or silent incomplete-universe result.

### Task 3: Review Risk/Strategy Boundaries and Run Release Checks

**Files:**
- Review only unless a concrete defect is demonstrated: `northline/engine.py`, `northline/sizing.py`, `northline/strategies/`, `northline/risk.py`, `northline/dashboard_data.py`, `northline/live_feed.py`, `streamlit_app.py`.
- Existing tests: `tests/test_engine_thresholds.py`, `tests/test_sizing.py`, `tests/test_strategies.py`, `tests/test_dashboard.py`, `tests/test_live_feed.py`.

- [x] **Step 1: Run existing risk and strategy regression tests**

Run: `python -m pytest -q tests/test_engine_thresholds.py tests/test_sizing.py tests/test_strategies.py tests/test_dashboard.py tests/test_live_feed.py`
Expected: PASS; invalid/stale books are excluded, Strategy B/D stay inactive, candidate size stays within depth and caps, and paper risk exposure persists across feed refreshes.

- [x] **Step 2: Run the full test suite**

Run: `python -m pytest -q`
Expected: all tests PASS.

- [x] **Step 3: Run the required deterministic simulation**

Run: `python -m northline run-sim --in-memory`
Expected: exit 0; report output and paper-trade count without claiming live readiness.

- [x] **Step 4: Verify the audit ledger in a temporary working directory**

Run: create a temporary directory, set `PYTHONPATH` to the repository root, then run `python -m northline init-ledger` and `python -m northline verify-ledger` from that directory.
Expected: verification JSON contains `"ok": true`; no database is created in the repository.

- [x] **Step 5: Check dependencies and compilation**

Run: `python -m pip check` and `python -m compileall -q northline app_pages streamlit_app.py`
Expected: no broken requirements or syntax errors.

- [x] **Step 6: Check the final diff**

Run: `git diff --check`
Expected: exit 0; only scoped edits from this review appear in the diff beyond the pre-existing worktree changes.

---
