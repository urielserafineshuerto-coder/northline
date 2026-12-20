#!/usr/bin/env python3
"""Validate and write a concise self-review run record; never reads the environment."""

from __future__ import annotations

import argparse
from datetime import datetime
import html
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any


_TOP_LEVEL_FIELDS = {
    "run_id", "started_at", "task_summary", "skills_used", "files_changed",
    "checks", "self_review", "limitations",
}
_SECRET_KEY_NAMES = {
    "apikey", "agentkey", "token", "password", "secret", "privatekey",
    "authorization", "credential", "credentials",
}
_SECRET_VALUE_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\barena_(?:agt|api)_[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}={0,2}\b", re.IGNORECASE),
)


def _contains_secret_key(value: Any) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if normalized in _SECRET_KEY_NAMES or any(
                marker in normalized for marker in ("token", "password", "secret", "credential", "privatekey", "apikey", "agentkey", "authorization")
            ) or _contains_secret_key(child):
                return True
    elif isinstance(value, list):
        return any(_contains_secret_key(item) for item in value)
    return False


def _contains_secret_value(value: Any) -> bool:
    if isinstance(value, str):
        return any(pattern.search(value) for pattern in _SECRET_VALUE_PATTERNS)
    if isinstance(value, dict):
        return any(_contains_secret_value(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_secret_value(item) for item in value)
    return False


def _is_relative_repo_path(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return (
        value not in {".", ".."}
        and not path.is_absolute()
        and all(part not in {"", ".", ".."} for part in path.parts)
    )


def validate_record(record: dict[str, object]) -> list[str]:
    """Return validation errors for the deliberately small, secret-free record schema."""
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["record must be a JSON object"]

    missing = sorted(_TOP_LEVEL_FIELDS - record.keys())
    extra = sorted(record.keys() - _TOP_LEVEL_FIELDS)
    if missing:
        errors.append("missing required fields: " + ", ".join(missing))
    if extra:
        errors.append("unknown fields are not allowed: " + ", ".join(str(item) for item in extra))
    if _contains_secret_key(record):
        errors.append("credential-like field names are not allowed")
    if _contains_secret_value(record):
        errors.append("secret-shaped values are not allowed")

    run_id = record.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", run_id):
        errors.append("run_id must be 1-80 safe filename characters")

    started_at = record.get("started_at")
    if not isinstance(started_at, str):
        errors.append("started_at must be an ISO-8601 timestamp with timezone")
    else:
        try:
            timestamp = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                errors.append("started_at must include a timezone")
        except ValueError:
            errors.append("started_at must be an ISO-8601 timestamp with timezone")

    if not isinstance(record.get("task_summary"), str) or not record.get("task_summary", "").strip():
        errors.append("task_summary must be a non-empty concise string")

    skills = record.get("skills_used")
    if not isinstance(skills, list):
        errors.append("skills_used must be a list")
    else:
        for index, skill in enumerate(skills):
            if not isinstance(skill, dict) or set(skill) != {"name", "path"}:
                errors.append(f"skills_used[{index}] must contain only name and path")
                continue
            if not isinstance(skill["name"], str) or not skill["name"].strip():
                errors.append(f"skills_used[{index}].name must be non-empty")
            if not _is_relative_repo_path(skill["path"]):
                errors.append(f"skills_used[{index}].path must be repository-relative")

    changed = record.get("files_changed")
    if not isinstance(changed, list):
        errors.append("files_changed must be a list")
    elif any(not _is_relative_repo_path(path) for path in changed):
        errors.append("files_changed entries must be repository-relative paths")

    checks = record.get("checks")
    if not isinstance(checks, list):
        errors.append("checks must be a list")
    else:
        for index, check in enumerate(checks):
            if not isinstance(check, dict) or set(check) != {"label", "exit_code", "summary"}:
                errors.append(f"checks[{index}] must contain only label, exit_code, and summary")
                continue
            if not isinstance(check["label"], str) or not check["label"].strip():
                errors.append(f"checks[{index}].label must be non-empty")
            if not isinstance(check["exit_code"], int) or isinstance(check["exit_code"], bool):
                errors.append(f"checks[{index}].exit_code must be an integer")
            if not isinstance(check["summary"], str) or not check["summary"].strip():
                errors.append(f"checks[{index}].summary must be non-empty")

    review = record.get("self_review")
    if not isinstance(review, dict) or set(review) != {"status", "findings"}:
        errors.append("self_review must contain only status and findings")
    else:
        if review["status"] != "self_review":
            errors.append("self_review.status must be 'self_review'")
        if not isinstance(review["findings"], list) or any(not isinstance(item, str) for item in review["findings"]):
            errors.append("self_review.findings must be a list of strings")

    limitations = record.get("limitations")
    if not isinstance(limitations, list) or any(not isinstance(item, str) for item in limitations):
        errors.append("limitations must be a list of strings")

    return errors


def _markdown_text(value: object) -> str:
    normalized = " ".join(str(value).splitlines())
    escaped = html.escape(normalized, quote=False)
    for character in ("\\", "`", "*", "_", "[", "]", "(", ")", "|", "#"):
        escaped = escaped.replace(character, "\\" + character)
    return escaped


def render_markdown(record: dict[str, object]) -> str:
    """Render only validated, explicit fields; never include commands or environment data."""
    lines = [
        f"# Run {_markdown_text(record['run_id'])}",
        "",
        f"- Started: {_markdown_text(record['started_at'])}",
        f"- Review mode: **self-review**",
        "",
        "## Task",
        "",
        _markdown_text(record["task_summary"]),
        "",
        "## Skills used",
        "",
    ]
    skills = record["skills_used"]
    if skills:
        lines.extend(f"- {_markdown_text(skill['name'])} ({_markdown_text(skill['path'])})" for skill in skills)
    else:
        lines.append("- None recorded")
    lines.extend(("", "## Files changed", ""))
    files = record["files_changed"]
    lines.extend(f"- `{_markdown_text(path)}`" for path in files) if files else lines.append("- None recorded")
    lines.extend(("", "## Checks", ""))
    checks = record["checks"]
    if checks:
        for check in checks:
            outcome = "passed" if check["exit_code"] == 0 else f"failed (exit {check['exit_code']})"
            lines.append(f"- {_markdown_text(check['label'])}: {outcome} — {_markdown_text(check['summary'])}")
    else:
        lines.append("- No checks recorded")
    lines.extend(("", "## Self-review findings", ""))
    findings = record["self_review"]["findings"]
    lines.extend(f"- {_markdown_text(item)}" for item in findings) if findings else lines.append("- None recorded")
    lines.extend(("", "## Limitations", ""))
    limitations = record["limitations"]
    lines.extend(f"- {_markdown_text(item)}" for item in limitations) if limitations else lines.append("- None recorded")
    lines.append("")
    return "\n".join(lines)


def write_record(record: dict[str, object], output_dir: Path) -> tuple[Path, Path]:
    errors = validate_record(record)
    if errors:
        raise ValueError("; ".join(errors))

    run_id = str(record["run_id"])
    json_path = output_dir / f"{run_id}.json"
    markdown_path = output_dir / f"{run_id}.md"
    if json_path.exists() or markdown_path.exists():
        raise FileExistsError(f"run record already exists: {run_id}")

    output_dir.mkdir(parents=True, exist_ok=True)
    json_text = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    markdown_text = render_markdown(record)
    created: list[Path] = []
    try:
        with json_path.open("x", encoding="utf-8") as handle:
            handle.write(json_text)
        created.append(json_path)
        with markdown_path.open("x", encoding="utf-8") as handle:
            handle.write(markdown_text)
        created.append(markdown_path)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return json_path, markdown_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="explicit JSON record; no environment collection")
    parser.add_argument("--out", required=True, type=Path, help="directory for the JSON and Markdown records")
    args = parser.parse_args(argv)

    try:
        record = json.loads(args.input.read_text(encoding="utf-8"))
        json_path, markdown_path = write_record(record, args.out)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote {json_path.name} and {markdown_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
