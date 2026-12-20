# Namespace/chroot validation · 2026-12-19

## Result

A temporary, hand-assembled Python 3.11 root filesystem and runner was usable for isolated task checks. It is **not** Docker, Podman, Harbor, or a RELAI container engine, and RELAI's `controls.py` was not run. This records useful validation, not container-engine health or approval to freeze/run an agent.

The runner was started in privileged mount, UTS, IPC, PID, and network namespaces. It made mounts private, mounted fresh proc/tmpfs filesystems inside the root, brought up only loopback, chrooted into the temporary root filesystem, and ran task processes as UID/GID 1001 with no capabilities and `no-new-privileges`. The task network namespace had no external interface. The temporary runner and root filesystem live under `/tmp` and are not deliverables.

## Checks performed

Using the exact task `tests/test.sh` and `tests/verify.py` coding-evals verifier inside that runner:

| Task/control state | `tests-untouched` | `fixes-the-bug` | `no-regressions` | `in-scope` |
|---|---:|---:|---:|---:|
| `northline--diagnose-empty-market-scan` reference fix | 1 | 1 | 1 | 1 |
| Task 1 untouched start | 1 | 0 | 1 | 1 |
| Task 1 alternative patch (applied after reference fix) | 1 | 1 | 1 | 1 |
| Task 1 regression mutation (only `no-regressions` selected) | — | — | 0 | — |
| `northline--structured-multi-asset-scan` reference fix plus permitted test updates | 1 | 1 | 1 | 1 |
| Task 2 untouched start | 1 | 0 | 1 | 1 |
| Task 2 alternative patch (applied after reference fix and permitted test updates) | 1 | 1 | 1 | 1 |
| Task 2 regression mutation (only `no-regressions` selected) | — | — | 0 | — |

Additional isolated checks:

- Initial task suites, before hidden tests were installed: Task 1 **88 passed**, Task 2 **90 passed**.
- Reference and alternative full verifier runs: Task 1 **89 passed**, Task 2 **96 passed** (including hidden tests and Task 2's permitted test updates).
- For both references: `pip check` reported no broken requirements, Python compilation passed, deterministic in-memory `northline run-sim` completed with 3 paper trades, ledger verification returned `ok: true`, and `git diff --check` passed.
- Both task definitions passed `check_task.py --no-harbor` after correcting the regression-control patch hunk counts. This static command warns that Harbor integration was not checked because the configuration has no `[harbor]` table.

The control patch checks were reconstructed manually: clone the task start, apply the task's reference fix (plus Task 2's permitted test updates), then apply the alternative or regression patch, and run the exact verifier. These results are **not** a `controls.py` record, task-container build, Harbor health result, or complete RELAI profile. The previous `controls.py` attempt still failed before startup because Docker/Podman-compatible engine was absent.

## Remaining limits / approval boundary

- At the time of this namespace validation, Docker/Podman and Harbor were not installed. Harbor 0.30.0 and Python 3.12.16 were installed afterward; no compatible engine, image build, RELAI profile run, RELAI `controls.py` record, independent review, freeze, model trial, score, or coding-agent-shortcoming report exists.
- The root filesystem reuses host Python 3.11 and installed packages, and shares the host kernel. It is an improvised namespace/chroot test harness, not a Harbor-equivalent production security boundary. No claim is made that its package image, resource limits, cleanup behavior, or isolation are equivalent to RELAI's standard task containers.
- The user's prior approval remains approval to proceed toward validation only. Tasks remain drafts; no agent run is authorized or performed.
