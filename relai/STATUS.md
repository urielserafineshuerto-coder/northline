# RELAI status · 2026-12-19
## Now
Build · Two Northline task drafts have received a test-first self-review, as authorized by the user. Both task bundles pass native-mode static checks. After authorization to relax constraints, I also ran verifier/control patches directly on the host in clean scratch clones: starts, references, regressions, and alternatives behaved as expected. This is not a sandboxed run or a `controls.py` record. `freeze.py --check` confirms both tasks remain unfrozen. The self-review is explicitly contaminated/non-blind because task prompts, implementation, tests, and reference material were inspected in advance; it is not an independent benchmark and makes no agent-performance claim. Details and test outcomes: [self-review](records/eval/self-review.md).

## Endpoint
The user chose to keep the completed self-review as the endpoint. No additional trial, freeze, or score is authorized or needed for this evaluation cycle. Preserve the contamination disclosure and do not characterize the host checks as sandboxed or as agent performance results.

## Coding evals
- Sources: two selected commit-derived candidates, not confirmed merged PRs; see [decisions](decisions.md) and [screening record](records/eval/screening/northline.json).
- Tasks: 2 draft tasks under `tests/`; normal `check_task.py` static checks pass in the declared native-runner mode (Harbor-only structure checks are skipped). User authorized a non-blind self-review; see [self-review](records/eval/self-review.md). Tasks remain unfrozen.
- Isolated namespace/chroot verifier and control outcomes: [validation record](records/eval/namespace-validation.md). Reference fixes and alternative patches passed all four code checks; untouched starts failed only the hidden behavior check; regression mutations scored zero on regression. This is not a RELAI `controls.py` or Harbor result.
- Earlier narrowed host reruns and runtime setup: [rerun record](records/eval/screening/northline-narrowed-rerun.md), [prerequisites](records/eval/environment-prerequisites.md).
- Agent performance: no trial or score; no evidence-based coding-agent shortcomings have been established.
