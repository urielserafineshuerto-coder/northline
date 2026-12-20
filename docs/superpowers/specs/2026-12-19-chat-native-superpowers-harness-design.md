# Chat-Native Superpowers Harness Design

## Intent
Create a repository-ready harness that lets the current Arena Agent Mode chat run a disciplined, single-model code review/improvement loop using installed `obra/superpowers` skills and the chat's native workspace tools. The user starts a task once; while the chat is active, the harness should keep moving through discovery, implementation, tests, self-review, and a concise run report without requiring approval at every intermediate step.

## Why
The user wants code improvement and self-review in this chat without model API keys, subagents, or task containers. The current chat already has model reasoning and workspace tools, but no supported API to let a local program call or resume this exact conversation. Therefore the harness is a playbook/toolkit for the chat, not a standalone autonomous model process. It stops when the chat session ends and does not claim an independent reviewer.

## Goals
- Discover and inventory installed skill directories at runtime; surface all discovered skills and read the relevant `obra/superpowers` instructions before taking actions.
- Guide one current-chat model through inspect → choose applicable Superpowers skills → implement/test → self-review → record results.
- Continue autonomously after the initial user task for safe, reversible work, with bounded iterations, timeouts, and explicit stop conditions.
- Keep changes on the active workspace/branch; preserve pre-existing edits; never commit, push, open a PR, or make external changes automatically.
- Produce a machine-readable and human-readable record of the task, skills invoked, files changed, commands/results, self-review findings, and unresolved risks.
- Require no API key and no calls to other agent/model services.

## Non-goals and anti-goals
- Do not try to call, scrape, automate, or resume the current chat through a private endpoint, browser session, or UI bridge.
- Do not continue running after the chat session ends or present local scripts as a self-invoking language model.
- Do not create or invoke subagents, containers, remote workers, or a second model.
- Do not execute untrusted project-provided scripts automatically, access secrets, change permissions, make network writes, or perform destructive Git operations.
- Do not describe self-review as independent review or as an agent benchmark.

## Approaches
1. **Chat-native skill + helper toolkit (chosen):** a `SKILL.md` is the entry point the current chat can read and follow. Small local scripts discover skills and write run records; they do not call a model. This matches the no-key/no-agent requirement and uses the current chat's existing workspace tools.
2. **Standalone local process:** can run static checks and tests but cannot reason about or generate improvements without a model endpoint; it fails the requested self-development behavior.
3. **Browser/UI bridge:** could imitate chat interactions but depends on undocumented UI behavior and credentials/session state; fragile and explicitly out of scope.

## Architecture
- **Entry skill:** a chat-native Superpowers skill documents the loop, safety gates, stop rules, and how to use other installed Superpowers skills. It instructs the current chat to enumerate the available skills rather than assume a fixed list.
- **Skill inventory helper:** a standard-library Python command scans configured skill roots for `SKILL.md`, extracts frontmatter name/description, emits a stable JSON/text inventory, and never executes skill content. Default roots are the current repo's `.agents/skills` and explicitly configured user-level skill roots.
- **Run record helper:** a standard-library command validates and writes a JSON run record plus a concise Markdown summary from explicitly supplied task/results. It does not collect environment variables, secrets, or unrestricted shell history.
- **Chat-owned execution:** the current chat performs code inspection, web research when requested, edits, and approved local checks through its native tools. The helper scripts only support inventory/reporting; they never recursively invoke a model.
- **Bounded loop:** one initial task, at most three improvement passes by default, then one self-review pass. Stop early when tests pass and no critical self-review findings remain; stop immediately on credential requests, destructive operations, external writes, unclear safety-sensitive intent, or commands outside the approved local-check policy.
- **Command policy:** no Docker/Podman or other containers. The harness does not provide OS-level isolation; project commands run in the existing chat workspace. It may run known read-only or test commands with timeouts, but must inspect unfamiliar commands/scripts before running them and disclose the environment boundary.
- **Git policy:** work only in the current workspace and current branch. Do not checkout/create branches, commit, push, or open PRs automatically. Preserve the starting dirty diff and report only the harness's additional changes separately.
- **Repository delivery:** proposed project slug is `chat-native-superpowers-harness`. Because this session is attached to the existing Northline branch, implementation will initially be prepared as a standalone project directory in that branch; creating/pushing a separate GitHub repository is not part of this session.

## Run lifecycle
1. Read the harness skill and inventory every configured skill root.
2. Read the task and relevant repository guidance; identify applicable Superpowers skills and follow them in the current chat.
3. Record the starting branch and dirty status without copying secrets or unrelated file contents into the run record.
4. Make bounded, task-scoped edits in the existing workspace; do not overwrite the user's pre-existing changes.
5. Run targeted tests, then the repository's declared checks; capture exit codes and concise output.
6. Perform one explicit self-review against the user request and project rules; fix only concrete issues within the original scope.
7. Write the run record and report changes, checks, limitations, and whether review was self-review.

## Research basis
- SWE-agent, *Agent-Computer Interfaces Enable Automated Software Engineering* (2024): design the coding agent's interface for repository navigation, editing, and test execution rather than exposing an unstructured tool surface. https://arxiv.org/abs/2405.15793
- OpenHands, *An Open Platform for AI Software Developers as Generalist Agents* (2025): modular agent/runtime design and execution isolation are important platform concerns. This harness borrows modularity but intentionally does not add containers or other agents. https://arxiv.org/abs/2407.16741
- SWE-Bench+, *Enhanced Coding Benchmark for LLMs* (2024): reported solution leakage and weak-test risks motivate explicit self-review labels and not treating passing tests alone as proof of correctness. https://arxiv.org/abs/2410.06992
- SWE-bench Goes Live! (2025): task freshness and repository diversity matter when claiming general coding capability; this harness will not make benchmark claims from its own self-review. https://arxiv.org/abs/2505.23419

## Constraints and defaults
- Skills: discover all, but only invoke skills installed in the project/user environment and requested or applicable; for this harness, use the `obra/superpowers` family as the coding workflow.
- Credentials: no provider key is needed or accepted by the harness; never read, request, or serialize API keys.
- Network: scripts make no network requests. The current chat may use its available web-search tool when the user asks for research, and citations stay in the run report.
- Autonomy: the user supplies the initial task; no intermediate approvals for safe edits/tests. The chat must stop for actions the current platform requires user authorization for or that exceed the stated safety policy.
- Review label: every result is marked `self_review`; there is no second-agent or independent-review mode.

## Acceptance criteria
- The project can be opened by this chat and its entry skill provides an actionable end-to-end workflow without API keys, other agents, or containers.
- Skill inventory tests cover missing roots, malformed/missing frontmatter, duplicate skill names, deterministic sorting, and never executing discovered files.
- Run-record tests cover valid/incomplete records, absent test commands, failed checks, and self-review labeling; serialized output contains no environment values or secrets.
- A dry-run example discovers skills and writes a sample run record without editing a target repository or executing project code.
- Documentation states clearly that the harness runs only while the chat is active and does not call itself.

## Delivery constraint
The proposed project slug is `chat-native-superpowers-harness`. The user approved proceeding with this delivery. This session cannot create or switch branches; scaffold the project as a repository-ready directory at `chat-native-superpowers-harness/` on the active `arena/4da0291c-northline` branch. Do not initialize a nested Git repository, create a remote, commit, or push. It can be extracted into a separate repository later through a session that permits that operation.
