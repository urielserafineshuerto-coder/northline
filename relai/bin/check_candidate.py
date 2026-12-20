#!/usr/bin/env python3
"""Check a candidate's changes.md entry before its measured comparison.

Usage:
  python3 relai/bin/check_candidate.py <candidate> [--changes PATH] [--state PATH] [--json]

Finds the last '## ' entry in changes.md whose heading names <candidate> as a whole word and
checks that it has the labeled lines relai/docs/files.md lists for a measured candidate (Plan, Challenge, Fires,
Detectable), each with text. A line may give the reason an item does not apply. Also notes when
the checkpoint (work/improve/state.json) is missing, unreadable or has no next step.
Defaults: relai/changes.md and relai/work/improve/state.json under the project root. Read-only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Report, relai_root

LABELS = ("Plan", "Challenge", "Fires", "Detectable")
LABEL_RE = re.compile(r"^\s*[-*]\s+(?:\*\*)?([A-Za-z]+)(?:\*\*)?\s*:(?:\*\*)?\s*(.*)$")


def entries(text: str) -> list[tuple[str, list[str]]]:
    found: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        if line.startswith("## "):
            found.append((line[3:].strip(), []))
        elif found:
            found[-1][1].append(line)
    return found


def check_entry(body: list[str], report: Report) -> None:
    values: dict[str, str] = {}
    for line in body:
        match = LABEL_RE.match(line)
        if match and match.group(1) in LABELS and match.group(1) not in values:
            values[match.group(1)] = match.group(2).strip()
    for label in LABELS:
        if label not in values:
            report.error(f"no '- {label}:' line (relai/docs/files.md, changes.md)")
        elif not values[label]:
            report.error(f"'- {label}:' is empty; give its content or the reason it does not apply")


def check_state(state: Path, report: Report) -> None:
    if not state.is_file():
        report.warn(f"no checkpoint at {state}; keep one current so the work can resume after earlier context is lost")
        return
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report.warn(f"{state} is not readable JSON: {exc}")
        return
    if not isinstance(data, dict) or not str(data.get("next_step") or "").strip():
        report.warn(f"{state} has no next_step")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("candidate", help="text that appears in the candidate's '## ' heading")
    parser.add_argument("--changes", help="the changes.md file (default: relai/changes.md)")
    parser.add_argument("--state", help="the checkpoint (default: relai/work/improve/state.json)")
    parser.add_argument("--json", action="store_true", help="machine-readable output on stdout")
    args = parser.parse_args()
    relai_dir = relai_root()
    changes = Path(args.changes) if args.changes else relai_dir / "changes.md"
    state = Path(args.state) if args.state else relai_dir / "work" / "improve" / "state.json"
    if not changes.is_file():
        print(f"error: {changes} does not exist", file=sys.stderr)
        return 2
    report = Report()
    name = re.compile(rf"(?<![\w.-]){re.escape(args.candidate)}(?![\w.-])")
    matching = [body for heading, body in entries(changes.read_text(encoding="utf-8", errors="replace"))
                if name.search(heading)]
    if not matching:
        report.error(f"no '## ' entry in {changes} mentions {args.candidate!r}")
    else:
        check_entry(matching[-1], report)
    check_state(state, report)
    return report.emit(f"candidate {args.candidate} in {changes}", args.json)


if __name__ == "__main__":
    sys.exit(main())
