# Narrowed candidate test rerun

Both sources are commit-derived candidates, not confirmed merged PRs. Results below supersede the earlier raw-probe counts for the narrowed task designs. Runs used local Python 3.11 / pytest 9.2.0 against commit archives and copied candidate tests; they were **not** isolated container replays.

## Candidate `a498941` — empty BNB scan diagnostics

- Start: `f5f607d04e2b8fb82968a092dc013f05a48d7ccb`
- Fix: `a498941a0b0288e92fe7b79933e5f88dbdb958bb`
- Retained only documented camelCase `variantData.priceFeedSymbol` diagnostics; excluded snake_case requirements.
- The existing camelCase BNB discovery test was run first and passed at both start and fix, so it is not discriminating and is not used as the task's primary check.
- Narrowed test uses a structured `BTC/USD` camelCase payload plus a title-only listing. Start: **1 failed** (`structured_underlying_counts` absent). Fix: **1 passed**. It also asserts zero BNB-eligible/scanned markets and no orderbook request.
- Local reference-fix smoke suite with this hidden test: **89 passed**. A separate requirement-consistent delimiter/quote-suffix normalizer variation also passed the same local suite and hidden test: **89 passed**.

## Candidate `0a87848` — structured multi-asset scan

- Start: `a498941a0b0288e92fe7b79933e5f88dbdb958bb`
- Fix: `0a87848ab10a224b71842bbd14c9fda04a00847e`
- Retained structured multi-asset defaults, explicit allowlisting, rejection of title-only/closed markets, Predict.fun and paper-only defaults, plus category display from explicit `underlying`. Excluded undocumented alias/compact-pair expectations. The misleading-title UI case is kept only to verify that structured ETH, not title text, determines the displayed category.
- Narrowed changed-test selection (config, scanner, allowlist, structured category): start **6 failed, 1 passed**; fix **7 passed**. Snake_case and alias-specific test cases were not selected.
- Task-specific hidden checks (default settings, default config, structured BNB+ETH scan versus title-only/closed listings, explicit allowlist, structured-category/no-title behavior): start **5 failed**; fix **5 passed**.
- A host-side full-suite trial of the candidate fix plus narrowed test updates and hidden tests passed: **96 passed**. A second, requirement-consistent normalizer implementation (delimiter/quote-suffix parsing over explicit structured values) also passed the same local suite and hidden checks: **96 passed**. This is a local smoke check only, not RELAI's isolated oracle/no-regression health run.

## Limits and next checks

After the user approved both drafts for validation, I attempted `repo_profile.py` for both selected starts. It stopped before any container ran with: `no running docker- or podman-compatible container engine`; `command -v` also found no Docker, Podman, `uv`, or Harbor. The RELAI replay/profile and controlled regression runs therefore remain pending. The local checks establish only that the narrowed tests distinguish these archived starts from fixes in this host environment. They do not establish complete task health, alternative-fix validity, evaluator validity, independent review, an agent trial, a score, or any coding-agent shortcoming. See the screening JSON at `records/eval/screening/northline.json` and decisions in `decisions.md`.
