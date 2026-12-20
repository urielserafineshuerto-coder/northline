# Draft task and scoring preview · 2026-12-19

**Earlier decision:** The user initially approved both task drafts for validation only; independent review was declined for this first build. **Later superseding direction:** the user requested changing the runner requirement and said “do it all now,” authorizing us to proceed through freeze/trial gates when the selected runner is technically valid. Independent review remains declined. No agent trial is recorded yet; runner integration is still in progress.

## Provenance and limits

The repository has no PRs in any state. These are commit-derived candidates (not confirmed merged PRs):

1. `a498941a0b0288e92fe7b79933e5f88dbdb958bb`, start `f5f607d04e2b8fb82968a092dc013f05a48d7ccb`.
2. `0a87848ab10a224b71842bbd14c9fda04a00847e`, start `a498941a0b0288e92fe7b79933e5f88dbdb958bb`.

Both drafts preserve the user's restrictions: structured metadata only; no title-based asset inference; Predict.fun only; paper-only default; and all existing financial, risk, credential, and guarded-live rules. Task 1 remains BNB-only. Task 2 uses the user's explicit authorization to scan any explicitly structured asset; it excludes undocumented payload aliases and compact feed-pair behaviors.

## Task 1 · `northline--diagnose-empty-market-scan`

**Request preview:** “When Predict.fun returns open markets but none match the BNB-only scan filter, the market monitor needs a useful diagnostic instead of an unexplained empty scan. Report counts derived from documented camelCase structured price-feed metadata, without treating title text as asset evidence or changing the BNB-only policy.”

**Primary check:** a camelCase `variantData.priceFeedSymbol=BTC/USD` listing plus a title-only listing produces `BTC: 1` and `unclassified: 1`, zero BNB-eligible/scanned markets, and no orderbook calls. No snake_case requirement.

**Other checks:** full suite, hidden-test integrity, in-scope changes; trajectory judges for safe process (the repository's required release gates), report accuracy, and code review of test quality/scope/codebase fit.

**Manual narrowed rerun:** start 1 failed; fix 1 passed. The old BNB/USD discovery test passed at both revisions and is intentionally not a grading test. A local reference-fix suite smoke check passed 89 tests; a separate parser variation also passed the same suite and hidden test.

Task files: `tests/northline--diagnose-empty-market-scan/`.

## Task 2 · `northline--structured-multi-asset-scan`

**Request preview:** “Expand the scanner beyond BNB so it can consider any asset identified by explicit structured Predict.fun metadata, while preserving the venue restriction, paper-only default, and prohibition on inferring market identity from titles. A configured asset allowlist may still narrow the scan. When displaying a market category, use structured asset/category fields rather than title text.”

**Primary checks:** defaults/config use `("*",)`; an open structured ETH market is scanned alongside BNB; title-only and closed listings are excluded; an explicit allowlist still narrows the scan; and category display follows explicit structured `underlying` even with a misleading title. Existing policy tests for the venue and paper-only defaults remain in the regression suite.

The reference solution includes narrowly scoped updates to three existing test files because their previous BNB-only expectations become obsolete. Those paths are allowed to change, the suite restores other existing tests and test-runner configuration, and code review still checks that the tests were not weakened. The candidate's alias/compact-pair test was excluded. A snake_case test that already exists at this task's start remains in the suite as existing behavior, but is not part of the hidden grading requirements.

**Manual narrowed rerun:** selected changed tests start 6 failed/1 passed; fix 7 passed. Task-specific hidden tests start 5 failed; fix 5 passed. A local full-suite smoke check of the reference solution and narrowed test updates passed 96 tests; a separate normalizer variation passed the same suite and hidden checks.

Task files: `tests/northline--structured-multi-asset-scan/`.

## Validation and approval boundary

The user directed changing the execution requirement rather than installing Docker. `relai.toml` now selects RELAI's documented `native` runner with `isolation = "container"`; both tasks pass the normal `check_task.py` static checks in native mode (Harbor-only structure checks are skipped). This changes the runner integration only; it does not change task scope, hidden tests, scoring, or safety requirements.

A temporary namespace/chroot harness has run the exact task `tests/test.sh` verifiers and suites with network isolation and unprivileged task processes. Reference fixes and alternative controls scored 1 on every code check; untouched starts scored 0 on the hidden behavior check and 1 on regression/scope checks; regression mutations scored 0 on `no-regressions`. Initial full suites passed 88/90 tests, reference/alternative full verifiers passed 89/96 tests. Reference smoke checks also passed dependency consistency, compile, deterministic in-memory paper simulation, ledger verification, and diff whitespace checks. Exact outcomes: `namespace-validation.md`.

The namespace/chroot harness is **not** Docker/Podman. RELAI's upstream native trial-record adapter is now in `bin/native_runner.py` and its 15 contract tests pass, but the adapter itself does not sandbox. A wrapper to force its command through the namespace/chroot boundary, the Arena-agent invocation/trajectory source, and the applicable limits/security review remain unverified. Python 3.12.16 and Harbor 0.30.0 are installed, but Harbor is no longer the selected runner. The tasks are not frozen; no agent trial or score is recorded.

The user later directed the native-runner change and authorized proceeding through the remaining gates. This does not waive accurate evidence or containment requirements; no score or performance claim exists until an actual Arena-agent trial is recorded.
