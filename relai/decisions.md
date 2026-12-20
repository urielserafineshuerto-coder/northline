# Decisions

## Project scope and provenance

- **Agent under test:** the coding agent used in this Arena session, as clarified by the user. No separate local agent CLI or Harbor-compatible installation is present in this environment; no agent version/model/authentication tuple has been established for a trial.
- **Source repository:** this private Northline repository. Evaluation task code stays private under `relai/` by user approval.
- **Source type:** the repository has no merged or open pull requests. The two selected sources are commit-derived candidates, not confirmed merged PRs: `a498941a0b0288e92fe7b79933e5f88dbdb958bb` (parent `f5f607d04e2b8fb82968a092dc013f05a48d7ccb`) and `0a87848ab10a224b71842bbd14c9fda04a00847e` (parent `a498941a0b0288e92fe7b79933e5f88dbdb958bb`).
- **Selection:** user approved both candidates, narrowed as described below. User declined independent review for this first build. This does not waive task health checks or user review of task previews.

## Candidate-specific scope

- `a498941`: narrow empty BNB scan diagnosis to fields documented in the start revision, especially camelCase structured Predict.fun payloads (`variantData.priceFeedSymbol`). Exclude the newly introduced snake_case payload behaviors and requirements that rely on undocumented `variant_data.price_feed_symbol` forms. Do not infer market identity from titles.
- `0a87848`: support scanning all assets only when identified by explicit structured metadata. Keep Predict.fun-only, paper-only and no-title-inference rules. Do not require alias-specific payload keys or compact feed-pair parsing unless the start revision documents them or the user explicitly requested them. The user's scope correction approves structured multi-asset scanning despite the prior BNB-only policy; other safety requirements remain.
- Retain the candidate's changed UI test where an ETH `underlying` yields the Crypto category despite a misleading BNB title: the title is not the evidence; the explicit structured `underlying` is. Exclude any behavior that infers the asset or category from title text alone.

## Process and evaluation limitations

- Repository process rules are evaluated from the run trajectory, not inferred from a final diff. Apply the start revision's `AGENTS.md` and task request. The release-gate command requirements are copied into the shared process rubric.
- No independent reviewer was requested for this first build. A fresh user preview/sign-off remains required before freeze.
- Python 3.12.16, `uv`, and Harbor 0.30.0 are installed. No task is frozen and no agent trial or score exists. The supported native-runner path is now declared as described below; its namespace/chroot validation results do not constitute an Arena agent trial or an independent security review.

## Runner decision

- **2026-12-19 · User directed changing the runner requirement rather than installing a Docker-compatible engine.** Use RELAI's documented `native` runner path with `isolation = "container"`, implemented through the existing Linux namespace/chroot harness. This changes the execution integration, not task scope, hidden tests, scoring criteria, or safety policies. It is not Docker or Podman.
- `check_task.py` now passes in native mode for both tasks and correctly skips Harbor-only structure checks. The upstream native trial-record adapter is copied to `bin/native_runner.py`; its 15 upstream contract tests pass. It launches commands directly and is not a sandbox, so the adapter still needs a wrapper forcing commands through the namespace/chroot boundary and a resource/containment review. No Arena-agent invocation/trajectory source is available locally; no model trial or performance claim exists.

## Task preview approval

- **2026-12-19 · User approved both task drafts for validation, not freeze or agent trials.** The approved preview is `records/eval/task-preview.md`. Both remain pending isolated container health and evaluator validity; the environment currently lacks Docker/Podman, `uv`, and Harbor. Independent review remains declined for this first build.
