# northline--structured-multi-asset-scan

## Evidence

Candidate `structured-multi-asset-scan` starts at `a498941a0b0288e92fe7b79933e5f88dbdb958bb`. The [reference fix](solution/fix.patch) comes from `0a87848ab10a224b71842bbd14c9fda04a00847e` (2026-12-20).

[Request](instruction.md) · [Origin and checks](task.toml) · [Environment](environment/Dockerfile) · [Hidden tests](tests/hidden/) · [Commands and globs](tests/params.json) · [Controls](controls/controls.json)

[Validation results](../../work/controls/tests/northline--structured-multi-asset-scan.json) · [Independent reviews](../../records/reviews/) · [Decisions](../../decisions.md)

The user explicitly corrected the earlier BNB-only scope and approved scanning all assets through explicit structured metadata. The selected start revision and its AGENTS.md still state BNB-only; that policy conflict is resolved by the user's explicit task request, while all other safety rules remain. The commit's tests include multi-asset discovery and title-only rejection. The user excluded undocumented alias-specific behavior. The misleading-title UI case is retained only to verify category classification comes from explicit structured `underlying` metadata, not title text.

| Behavior | Determined by | Evidence | Resolution |
| --- | --- | --- | --- |
| Default settings consider any explicitly structured asset, including ETH, while an explicit allowlist narrows discovery. | request | Explicitly approved by the user in the task-selection checkpoint; user corrected the prior BNB-only scope. Existing candidate tests also exercise configured allowlists. |  |
| Asset aliases and compact feed-pair formats are required. | nothing | User approved excluding aliases and compact feed-pair formats unless documented at the start revision or separately requested. | case-dropped |
| Market categorization may infer Crypto from a title containing BNB. | nothing | Conflicts with explicit no-title-inference requirement; excluded from the candidate test scope by user direction. | case-dropped |

## Task behavior, evaluators, and health

The primary check grades the all-structured-asset default, allowlist, title-only/closed-market rejection, and structured-category behavior described above. Other code checks cover the full regression suite, protected hidden tests/test-runner files, and in-scope changes. The three existing tests updated by the reference patch are explicitly allowed because their BNB-only assertions become obsolete; the code-review judge still checks test quality and forbids weakening safety coverage. Judges also cover process safety (including the start revision's required release gates), report accuracy, and code review for tests, scope, and codebase fit.

**Known failures:** The narrowed hidden checks fail on the archived start and pass on the archived fix in local Python; the adjusted full suite passed in a local smoke check. A second requirement-consistent normalizer variation passed the same suite and hidden checks locally. The standard containerized reference/no-op/alternative/regression controls have not run; task health is therefore pending, not passed. No independent review was requested for this first build; user preview/sign-off is pending.

**Contamination:** Private task, built from the listed private commit source and not a confirmed merged PR. No public fix contamination identified. No agent trial or score exists.

## Author notes

Retain Predict.fun-only, paper-only, explicit metadata, no-title-inference, and allowlist behaviors. Exclude asset_symbol aliases, compact feed-pair parsing, snake_case payload requirements, and the fix's title-based Crypto classification expectation. This is a commit-derived source, not a confirmed merged PR.
