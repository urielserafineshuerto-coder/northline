# Native trial adapter · 2026-12-19

## Source and integration

Selected RELAI's own native trial-record launcher as the closest fit: `relai-ai/agent-eval-loop`, commit `906a2f7e1bebe7ae838edc9452a35957e26c8b37`, file `examples/native_runner.py`.

Copied it without functional edits to `relai/bin/native_runner.py`. It writes RELAI-compatible run/trial JSON, snapshots evaluator definitions and task checksums, isolates trial environments to explicitly passed variable names, handles retries/timeouts, and records trajectories, usage, verifier results, and exceptions. Provenance is recorded in `relai/UPSTREAM.md`.

## Validation

- Ran the upstream `tests/test_native_runner.py` suite against the copied adapter: **15 passed**.
- Ran local adapter/summarizer smokes against a synthetic task: a valid score of 1 was reported as scored; a valid score of 0 remained a scored failure; an empty reward file was reported as evaluator error (`no score in reward.json`), not as success.
- These are adapter-format tests only, not Northline task trials and not coding-agent results.

## Required wrapper / limits

The upstream script itself explicitly launches its command directly and does **not** sandbox. Northline must wrap the command in the namespace/chroot boundary and review its filesystem, network, privilege, resource and cleanup limits before any real agent trial. That wrapper is not yet integrated.

A fresh command inventory (`arena-agent`, `arena`, `agent`, `codex`, `claude`, `gemini`, `opencode`, `aider`, `openhands`, `harbor`) found only Harbor 0.30.0; no Arena-agent executable or invocation source is exposed. `relai.toml` also has no agent entry. Therefore this adapter has not run the target agent and contains no authentic trajectory. No score, freeze, or agent-performance claim is made here.
