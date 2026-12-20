# northline--diagnose-empty-market-scan

## Evidence

Candidate `diagnose-empty-market-scan` starts at `f5f607d04e2b8fb82968a092dc013f05a48d7ccb`. The [reference fix](solution/fix.patch) comes from `a498941a0b0288e92fe7b79933e5f88dbdb958bb` (2026-12-19).

[Request](instruction.md) · [Origin and checks](task.toml) · [Environment](environment/Dockerfile) · [Hidden tests](tests/hidden/) · [Commands and globs](tests/params.json) · [Controls](controls/controls.json)

[Validation results](../../work/controls/tests/northline--diagnose-empty-market-scan.json) · [Independent reviews](../../records/reviews/) · [Decisions](../../decisions.md)

The selected commit is specifically titled 'Diagnose empty BNB market scans' and adds a market-monitor warning plus structured-underlying diagnostics. The user approved narrowing the candidate to documented camelCase payloads and excluding undocumented snake_case payload requirements.

| Behavior | Determined by | Evidence | Resolution |
| --- | --- | --- | --- |
| The pre-existing BNB/USD camelCase discovery test is the discriminating behavior for this candidate. | existing-test | Rerun showed this test passes at both start and fix, so it does not distinguish the selected change and is excluded from the task grading cases. | case-dropped |
| Snake_case structured feed payloads are required. | nothing | The user approved narrowing out this requirement because the start revision does not document these payload fields. | case-dropped |
| When listings exist but no BNB market is eligible, counts from documented camelCase structured price-feed metadata are reported, unclassified listings stay unclassified, and no orderbooks are requested. | request | The user approved the empty-scan diagnostic candidate with undocumented snake_case payload requirements excluded. Narrowed manual test uses variantData.priceFeedSymbol=BTC/USD and a title-only listing; the exact test fails at start and passes at fix. |  |

## Task behavior, evaluators, and health

The primary check grades the documented camelCase structured-diagnostics behavior described above. Other code checks cover the full regression suite, protected hidden tests/test-runner files, and in-scope changes. Judges cover process safety (including the start revision's required release gates), report accuracy, and code review for tests, scope, and codebase fit.

**Known failures:** The narrowed hidden test fails on the archived start and passes on the archived fix in local Python; the local reference-fix suite smoke check passed 89 tests. A separate normalizer variation passed the same suite and hidden test locally. The standard containerized reference/no-op/alternative/regression controls have not run; task health is therefore pending, not passed. No independent review was requested for this first build; user preview/sign-off is pending.

**Contamination:** Private task, built from the listed private commit source and not a confirmed merged PR. No public fix contamination identified. No agent trial or score exists.

## Author notes

Use only camelCase variantData.priceFeedSymbol in hidden coverage. Do not require variant_data.price_feed_symbol, other snake_case variants, title inference, or a multi-asset policy change. The prior-start test for BNB/USD passes unchanged at start and fix, so it is not used as a discriminating task check. This is a commit-derived source, not a confirmed merged PR.
