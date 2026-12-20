#!/usr/bin/env python3
"""Inventory installed SKILL.md files without executing their contents."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any


SKILL_FILENAME = "SKILL.md"


def _diagnostic(code: str, root_index: int, path: str = "") -> dict[str, object]:
    item: dict[str, object] = {"code": code, "root_index": root_index}
    if path:
        item["path"] = path
    return item


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _read_skill(path: Path, root: Path, root_index: int) -> tuple[dict[str, object], list[dict[str, object]]]:
    relative_path = path.relative_to(root).as_posix()
    diagnostics: list[dict[str, object]] = []
    entry: dict[str, object] = {
        "name": path.parent.name,
        "description": "",
        "root_index": root_index,
        "path": relative_path,
        "valid": False,
        "diagnostics": [],
    }

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        diagnostics.append(_diagnostic("unreadable_skill", root_index, relative_path))
        entry["diagnostics"] = [item["code"] for item in diagnostics]
        return entry, diagnostics

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        diagnostics.append(_diagnostic("missing_frontmatter", root_index, relative_path))
        entry["diagnostics"] = [item["code"] for item in diagnostics]
        return entry, diagnostics

    try:
        closing = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
    except StopIteration:
        diagnostics.append(_diagnostic("unclosed_frontmatter", root_index, relative_path))
        entry["diagnostics"] = [item["code"] for item in diagnostics]
        return entry, diagnostics

    fields: dict[str, str] = {}
    for line in lines[1:closing]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            diagnostics.append(_diagnostic("malformed_frontmatter", root_index, relative_path))
            continue
        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        if key not in {"name", "description"}:
            continue
        if key in fields:
            diagnostics.append(_diagnostic("duplicate_frontmatter_field", root_index, relative_path))
            continue
        fields[key] = _unquote(raw_value)

    name = fields.get("name", "").strip()
    description = fields.get("description", "").strip()
    if name:
        entry["name"] = name
    else:
        diagnostics.append(_diagnostic("missing_name", root_index, relative_path))
    if description:
        entry["description"] = description
    else:
        diagnostics.append(_diagnostic("missing_description", root_index, relative_path))

    entry["valid"] = not diagnostics and bool(name and description)
    entry["diagnostics"] = [item["code"] for item in diagnostics]
    return entry, diagnostics


def _walk_error(root_index: int, root: Path, error: OSError) -> dict[str, object]:
    try:
        relative = Path(error.filename or root).relative_to(root).as_posix()
    except (ValueError, TypeError):
        relative = ""
    return _diagnostic("unreadable_directory", root_index, relative)


def discover(roots: list[Path]) -> dict[str, Any]:
    """Return a stable inventory and diagnostics for the supplied skill roots."""
    skills: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []
    seen_roots: set[str] = set()

    for root_index, raw_root in enumerate(roots):
        root = Path(raw_root).expanduser()
        root_key = os.path.abspath(os.fspath(root))
        if root_key in seen_roots:
            diagnostics.append(_diagnostic("duplicate_root", root_index))
            continue
        seen_roots.add(root_key)

        if root.is_symlink():
            diagnostics.append(_diagnostic("symlink_root", root_index))
            continue
        if not root.exists():
            diagnostics.append(_diagnostic("missing_root", root_index))
            continue
        if not root.is_dir():
            diagnostics.append(_diagnostic("not_a_directory", root_index))
            continue

        def onerror(error: OSError, *, index: int = root_index, base: Path = root) -> None:
            diagnostics.append(_walk_error(index, base, error))

        for current, directories, files in os.walk(root, followlinks=False, onerror=onerror):
            current_path = Path(current)
            directories[:] = sorted(
                directory for directory in directories
                if not (current_path / directory).is_symlink()
            )
            if SKILL_FILENAME not in files:
                continue
            skill_path = current_path / SKILL_FILENAME
            if skill_path.is_symlink():
                diagnostics.append(_diagnostic(
                    "symlink_skill_file", root_index, skill_path.relative_to(root).as_posix()
                ))
                continue
            entry, entry_diagnostics = _read_skill(skill_path, root, root_index)
            skills.append(entry)
            diagnostics.extend(entry_diagnostics)

    skills.sort(key=lambda item: (
        str(item["name"]).casefold(),
        int(item["root_index"]),
        str(item["path"]).casefold(),
    ))
    name_counts: dict[str, int] = {}
    for entry in skills:
        normalized = str(entry["name"]).casefold()
        name_counts[normalized] = name_counts.get(normalized, 0) + 1
    for entry in skills:
        if name_counts[str(entry["name"]).casefold()] > 1:
            entry["valid"] = False
            entry_diagnostics = list(entry["diagnostics"])
            if "duplicate_name" not in entry_diagnostics:
                entry_diagnostics.append("duplicate_name")
                entry["diagnostics"] = entry_diagnostics
            diagnostics.append(_diagnostic(
                "duplicate_name", int(entry["root_index"]), str(entry["path"])
            ))

    diagnostics.sort(key=lambda item: (
        int(item.get("root_index", -1)),
        str(item.get("path", "")).casefold(),
        str(item["code"]),
    ))
    return {"skills": skills, "diagnostics": diagnostics}


def _default_roots() -> list[Path]:
    candidates = [base / ".agents" / "skills" for base in (Path.cwd(), *Path.cwd().parents)]
    candidates.append(Path.home() / ".agents" / "skills")
    roots: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.abspath(os.fspath(candidate))
        if key not in seen and candidate.exists():
            roots.append(candidate)
            seen.add(key)
    return roots


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", type=Path, help="skill root; may be repeated")
    parser.add_argument("--format", choices=("json", "text"), default="text")
    args = parser.parse_args(argv)
    roots = args.root if args.root is not None else _default_roots()
    inventory = discover(roots)

    if args.format == "json":
        print(json.dumps(inventory, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        for skill in inventory["skills"]:
            state = "valid" if skill["valid"] else "needs attention"
            print(f"{skill['name']} [{state}] — root {skill['root_index']}:{skill['path']}")
            if skill["description"]:
                print(f"  {skill['description']}")
        for item in inventory["diagnostics"]:
            path = f" ({item['path']})" if item.get("path") else ""
            print(f"warning: {item['code']} at root {item['root_index']}{path}", file=sys.stderr)
        if not inventory["skills"] and not inventory["diagnostics"]:
            print("No skill roots found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
