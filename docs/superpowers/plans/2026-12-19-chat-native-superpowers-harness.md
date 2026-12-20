# Chat-Native Superpowers Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a repository-ready, no-key toolkit that lets the current chat discover Superpowers skills, conduct bounded code-improvement loops, and record honest self-review results.

**Architecture:** A chat-invoked `SKILL.md` owns reasoning and tool use. Two standard-library Python CLIs inventory installed `SKILL.md` files and validate/write explicit run records; neither invokes models, executes skills, or runs project code. `unittest` exercises the helpers with temporary directories.

**Tech Stack:** Python 3.11+ standard library; Markdown; JSON; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-19-chat-native-superpowers-harness-design.md`

## Global Constraints

- No model/API key, model endpoint, subagent, container, remote worker, or browser bridge.
- The current chat supplies reasoning and uses its existing workspace tools; scripts never call a model.
- The harness must stop when the chat session ends and must not claim background or self-invoking behavior.
- Do not create branches, nested Git repositories, remotes, commits, pushes, or pull requests.
- Do not collect environment values, credentials, unrestricted command history, or execute discovered skill files.
- Do not overwrite pre-existing user changes; label every run as self-review.

## Review Focus

- Skill roots absent, unreadable, or containing symlinks: inventory deterministically without following symlinks; tested in Task 1.
- Missing/malformed frontmatter or duplicate skill names: retain an entry with diagnostics rather than silently dropping it; tested in Task 1.
- Markdown metacharacters and missing optional run fields: render a valid, readable report or reject incomplete records; tested in Task 2.
- Secret-shaped fields/values in a record: reject or redact before writing; test in Task 2.
- A run with a failed check or self-review finding: preserve failure status and never label the run as an independent review; tested in Task 2.

---

### Task 1: Build the Safe Skill Inventory CLI

**Files:**
- Create: `chat-native-superpowers-harness/scripts/discover_skills.py`
- Create: `chat-native-superpowers-harness/tests/test_discover_skills.py`

**Interface:** `discover_skills.discover(roots: list[Path]) -> dict[str, object]` returns stable `skills` and `diagnostics` arrays. Each skill entry contains `name`, `description`, `root_index`, root-relative `path`, `valid`, and `diagnostics`; malformed files remain represented. CLI accepts repeated `--root PATH` and `--format json|text`; with no root, discover `.agents/skills` in the current directory, its parents, and `$HOME/.agents/skills` if present.

- [x] **Step 1: Write failing `unittest` cases** for a valid skill, absent roots, absent/malformed frontmatter, duplicate names, deterministic ordering, and symlinked skill files/directories that must not be followed. Tests exercise the CLI with real temporary files, avoiding imports of the not-yet-created module.
- [x] **Step 2: Run tests to confirm the implementation is missing**: `python -m unittest discover -s chat-native-superpowers-harness/tests -p 'test_discover_skills.py' -v` (6 initial failures, each caused by the missing CLI script).
- [x] **Step 3: Implement frontmatter parsing and deterministic inventory** using only `pathlib`, `os`, `re`, and `json`; never import or execute discovered content.
- [x] **Step 4: Run focused tests and the repository suite**; inventory tests: 7 passed; Northline suite: 106 passed. Inventorying installed skills reported 23 entries, 0 diagnostics, all valid.

### Task 2: Build the Explicit Run-Record Writer

**Files:**
- Create: `chat-native-superpowers-harness/scripts/write_run_record.py`
- Create: `chat-native-superpowers-harness/schema/run-record.schema.json`
- Create: `chat-native-superpowers-harness/tests/test_write_run_record.py`

**Interface:** `validate_record(record: dict[str, object]) -> list[str]`; `render_markdown(record: dict[str, object]) -> str`; CLI accepts `--input JSON_PATH --out DIR`, validates a strict schema, then writes `<run_id>.json` and `<run_id>.md`. Required fields: `run_id`, `started_at`, `task_summary`, `skills_used`, `files_changed`, `checks`, `self_review`, and `limitations`. `skills_used` contains only skill names and root-relative paths; `files_changed` contains repository-relative paths; each check has exactly `label`, `exit_code`, and concise `summary`; `self_review` has `status="self_review"` and `findings`. No raw environment, shell commands/history, credentials, or unknown fields are accepted.

- [x] **Step 1: Write failing tests** for valid output, missing required keys, failed check preservation, self-review labeling, Markdown escaping, nested credential-key and token-shaped-value rejection, path traversal rejection, environment-secret non-serialization, and refusal to overwrite an existing run ID. Tests run the actual CLI in subprocesses with temporary input/output files.
- [x] **Step 2: Run tests to confirm the writer is missing**: `python -m unittest discover -s chat-native-superpowers-harness/tests -p 'test_write_run_record.py' -v` (initial tests failed because the writer script was absent).
- [x] **Step 3: Implement strict validation and deterministic JSON/Markdown output**; reject credential-like keys at any nesting level and known token-shaped values; never read environment variables. Added the companion JSON Schema.
- [x] **Step 4: Run focused tests**; 8 run-record tests pass. Valid records write both files, invalid/secret-bearing records write nothing, failed checks remain failed, and existing run IDs are not overwritten.

### Task 3: Add the Chat-Native Skill and User Documentation

**Files:**
- Create: `chat-native-superpowers-harness/SKILL.md`
- Create: `chat-native-superpowers-harness/README.md`
- Create: `chat-native-superpowers-harness/docs/research.md`
- Create: `chat-native-superpowers-harness/.gitignore`

- [x] **Step 1: Document the run lifecycle** in `SKILL.md`: inventory and read applicable skills, preserve initial dirty state, make bounded edits, run approved checks, self-review once, and record results. It states at most three improvement passes by default and clear stop conditions.
- [x] **Step 2: Document setup and limitations** in `README.md`: Python 3.11+, exact helper commands, current-chat invocation, no API key, no containers/agents, no continuation after chat ends, no automatic Git writes, no independent-review claim, and no OS isolation guarantee.
- [x] **Step 3: Record research links and design implications** in `docs/research.md` for all four planned sources without unsupported performance claims.
- [x] **Step 4: Ignore generated local run records** under `runs/`; executed the documented inventory and report commands as a smoke/dry run.

### Task 4: End-to-End Dry Run and Final Review

**Files:**
- Review the complete `chat-native-superpowers-harness/` project and current worktree; do not modify Northline product behavior.

- [x] **Step 1: Run the harness unit tests**: `python -m unittest discover -s chat-native-superpowers-harness/tests -v`; 15 tests passed.
- [x] **Step 2: Run the inventory CLI** twice against `.agents/skills`; JSON output was byte-for-byte stable, with 23 valid skills and zero diagnostics. Inventory reads skill files as data and makes no network requests.
- [x] **Step 3: Generate a sample run record in `/tmp`**; JSON and Markdown were both written and checked for explicit `self_review`; the record notes that project checks were not run. No project check was executed by this smoke run.
- [x] **Step 4: Run `git diff --check` and inspect status/diff**; no whitespace errors. Harness changes are isolated under `chat-native-superpowers-harness/`; pre-existing Northline modifications were left untouched. Plan/spec docs and ledger were updated for this harness task.

---

## Plan Self-Review

- Spec coverage: skill discovery, chat-operated loop, record format, safety limits, research notes, and delivery constraints each map to Tasks 1–4.
- Interface consistency: inventory schema feeds `skills_used`; run record CLI consumes explicit JSON; neither script has an agent/model API.
- Tests cover the five Review Focus inputs in Tasks 1–2; Task 4 exercises documented examples.
- The harness itself does not guarantee OS isolation; README and skill must state that all commands run in the current chat workspace environment.
