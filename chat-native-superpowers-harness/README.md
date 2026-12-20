# Chat-Native Superpowers Harness

A small, repository-ready toolkit for a coding workflow operated by the **current chat**: discover applicable installed Superpowers skills, make bounded code changes, run approved checks, self-review, and write a concise run record.

This is a playbook plus two local reporting helpers, **not a standalone coding agent**. The chat itself performs reasoning, workspace inspection, edits, and checks. Helpers are Python standard-library only and do not call models, make network requests, execute skill files, or run project code. They need no API keys.

## Boundaries

- A user starts a task in the current chat. The harness cannot call or resume that chat and cannot continue after the session ends.
- No other agents/subagents, containers, remote workers, browser bridges, or model endpoints are used.
- No background continuation, automatic branch changes, commits, pushes, pull requests, or external writes.
- This makes **no OS isolation guarantee**: commands the chat elects to run execute in the existing workspace environment, not a Docker/Podman/container sandbox.
- Each result is a **self-review**, not an independent review or agent-performance score.
- The project is isolated in this directory and is not wired into Northline runtime, package discovery, or deployment configuration.

## Requirements

- Python 3.11 or newer.
- Run commands from the Northline repository root unless noted.
- No third-party Python packages or API keys.

## Discover skills

The inventory helper reads `SKILL.md` files as data, extracts basic `name` and `description` frontmatter, and emits a deterministic inventory with diagnostics. It never executes skill contents and does not follow symlinks.

```sh
python chat-native-superpowers-harness/scripts/discover_skills.py \
  --root .agents/skills \
  --format json
```

Supply multiple roots by repeating `--root`, for example `--root /path/to/user/.agents/skills`. To use the default search (existing `.agents/skills` roots from the current directory upward, plus `$HOME/.agents/skills`), omit `--root`:

```sh
python chat-native-superpowers-harness/scripts/discover_skills.py --format text
```

Review diagnostics and read the relevant installed skill instructions in the active chat before applying them. Discovery itself does not decide which skill is applicable.

## Write a run record

Create an explicit JSON input; do not paste secrets, environment values, unrestricted commands, or raw shell history. Example from the repository root:

```sh
cat > /tmp/harness-run.json <<'JSON'
{
  "run_id": "example-001",
  "started_at": "2026-12-19T10:00:00Z",
  "task_summary": "Document a small safe maintenance change.",
  "skills_used": [],
  "files_changed": ["docs/example.md"],
  "checks": [
    {"label": "documentation-review", "exit_code": 0, "summary": "Reviewed the rendered Markdown."}
  ],
  "self_review": {"status": "self_review", "findings": []},
  "limitations": ["No independent reviewer was used."]
}
JSON
python chat-native-superpowers-harness/scripts/write_run_record.py \
  --input /tmp/harness-run.json \
  --out chat-native-superpowers-harness/runs
```

The helper validates a strict schema, checks for nested credential-like field names and common secret-shaped strings, requires repository-relative paths, and writes `<run_id>.json` plus `<run_id>.md`. It never reads environment variables and refuses to overwrite an existing run ID. A failed check remains failed in both reports; do not replace its exit code with a passing value. The JSON Schema is in `schema/run-record.schema.json`; the Python writer also applies additional secret checks.

Run records are local artifacts and are ignored by Git under `runs/`. Keep the temporary input outside the repository or remove it after the report is written.

## Tests

From the repository root:

```sh
python -m unittest discover -s chat-native-superpowers-harness/tests -v
```

These tests use temporary directories and subprocesses to exercise the actual command-line tools.

## In-chat workflow

Ask the current chat to use `chat-native-superpowers-harness/SKILL.md` for a task. It inspects the repo guidance and initial dirty worktree, inventories configured skill roots, reads applicable instructions, performs at most three bounded improvement passes by default, runs approved checks, completes one explicit self-review, and creates an honest record. The workflow stops for unsafe or unclear actions and when the chat ends. It does not continue on its own.

See [research notes](docs/research.md) for the design references.
