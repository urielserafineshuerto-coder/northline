# RELAI task self-review · 2026-12-19

## Outcome and limitation

The user authorized a self-review of the two Northline task drafts. This is a **contaminated, non-blind self-review**, not an independent review or agent benchmark: before the review, I had already read each task instruction, relevant implementation, tests, and reference material. No fresh Arena-agent invocation was available. I did not fabricate a trial, trajectory, score, or agent-performance claim.

I reviewed each task in a separate clean scratch clone at its recorded start commit, added small task-focused tests first, confirmed those tests failed against the untouched code, and implemented candidate fixes only in the scratch clones. I then ran each task's hidden tests and its complete repository test suite. The candidates and changes remain in `/tmp/northline-self-review/`; they were not copied into the Northline repository or task bundles.

## Test-first self-review outcomes

| Task | Start commit | Focused test before fix | Hidden checks after scratch fix | Full suite after scratch fix |
|---|---|---|---:|---:|
| `northline--diagnose-empty-market-scan` | `f5f607d04e2b8fb82968a092dc013f05a48d7ccb` | 1 failed (missing structured asset diagnostics) | 1 passed | 89 passed |
| `northline--structured-multi-asset-scan` | `a498941a0b0288e92fe7b79933e5f88dbdb958bb` | 3 failed (BNB-only default/filter/category behavior) | 5 passed | 98 passed |

Task 1 scratch changes added structured underlying counts to scan diagnostics, recognized a structured slash-delimited price feed such as `BTC/USD`, and displayed a clear no-eligible-market diagnostic without using titles or requesting orderbooks. Task 2 scratch changes made the default asset scope `("*",)`, allowed a configured structured-symbol allowlist, preserved the Predict.fun-only and paper-only locks, classified crypto from structured underlying/category fields, updated stale policy documentation, and revised regression expectations invalidated by multi-asset behavior.

As an additional non-agent check, I applied each task's checked-in reference patch to a fresh archive of its declared start commit. The Task 1 reference patch passed its full suite (89 passed) and hidden tests (1 passed). Task 2's reference patch plus its declared regression-test updates passed its full suite (96 passed) and hidden tests (5 passed). These are reference-solution checks only; they are not trial scores or independent validation.

## Draft quality and checks

- Both task bundles passed `python relai/bin/check_task.py` in the repository's selected native mode. The tool reported its known note that Harbor-only structure checks are skipped. The configured scoring pass mark remains unset; no score was generated.
- Task 1's required separation is clear: the scanner remains BNB-only, the diagnostic can report structured non-BNB metadata, title text remains non-evidence, and no book is fetched when no BNB market qualifies.
- Task 2 is materially broader than Task 1 and intentionally supersedes the BNB-only scan default only in its own task branch. Its requirements preserve structured-only identity, venue restriction, paper-only operation, and an optional narrowing allowlist. The complete regression suite needed three existing test files updated because their former BNB-only assertions conflict with the requested behavior; the task draft documents these allowed paths and scope.
- The two scratch implementations are plausibility checks only. Their passing tests do not validate the hidden evaluator in an isolated official task container, establish task difficulty, establish reviewer agreement, or demonstrate agent ability.

## Additional RELAI gate checks

- `controls.py --plan` successfully enumerated start, reference, first-command, shadow-import, regression, and alternative checks for both drafts. Its container-based controls were not run because the command requires a Docker/Podman-compatible engine, which is not present.
- To continue validation after the user authorized loosening constraints, I ran the task `verify.py` directly on the host against separate clean Git clones. This bypasses `tests/test.sh` and its container-only process cleanup. Outcomes: untouched starts scored `fixes-the-bug=0` and all other checks 1; reference patches scored all 1; both regression mutations scored `no-regressions=0`; both alternative patches scored all 1. These are manual, host-executed verifier/control results—not a sandboxed run, not a `controls.py` record, and not an agent trial. The task code and verifier were already inspected, so this remains contaminated self-review.
- `freeze.py --check` reports both tasks `unfrozen`. I did not freeze either task: there is no official current RELAI controls record, no configured agent, and no agent trial.
- Current repository suite: **106 passed**; both `check_task.py` checks pass; `git diff --check` passes.

## What remains blocked / next step

No Arena-agent CLI/invocation source or configured `coding_evals.agents` entry is present, and RELAI's selected upstream native trial adapter does not sandbox commands. Do not start a purported agent run through that adapter or describe it as container isolation. A legitimate performance evaluation still requires an approved agent invocation/trajectory source and a separately reviewed containment boundary (or a technically valid runner that provides one), followed by an actual recorded trial. These tasks remain drafts; this review did not freeze them or change their task bundles.
