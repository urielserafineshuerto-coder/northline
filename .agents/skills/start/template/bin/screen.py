#!/usr/bin/env python3
"""Screen a repository's history for coding-task candidates, and replay their tests without a model.

Usage:
  python3 relai/bin/screen.py <repo key> inventory [--since DATE] [--until DATE] [--max-files N] [--branch NAME]
          [--no-fetch]
  python3 relai/bin/screen.py <repo key> add --start REV --fix REV [--id ID] [--ref TEXT]
  python3 relai/bin/screen.py <repo key> replay <id> [<id> ...] [--attempt REV ...] [--jobs N]
          [--engine docker|podman]
  python3 relai/bin/screen.py <repo key> case <id> --behavior TEXT --determined-by WHERE --evidence TEXT
          [--resolution stated-in-request|case-dropped] [--number N]
  python3 relai/bin/screen.py <repo key> verdict <id> keep|reserve|drop --reason TEXT [--by WHO]
  python3 relai/bin/screen.py <repo key> design FILE
  python3 relai/bin/screen.py <repo key> show <id> | status

The record is relai/records/eval/screening/<key>.json: every candidate with its commits, files, replays,
fairness cases and verdict, so a later round sees what was already screened and why it was dropped.

inventory walks the first-parent history of one branch of [coding_evals].repos[<key>] with git alone, so it
needs no hosting service. The branch is the one the repository's HEAD names now, which for a local checkout
is the branch checked out: name another with --branch. A merge commit's change is from its first parent to the merge; any other
commit's is from its parent to itself (a squash or a direct commit). It keeps a change that touches test
files and other files together, using the profile's test_globs (docs/files.md, *A repository profile*) or
common test paths, and adds only changes the record does not hold yet. A pull request merged by rebasing
several commits has no single commit: record it with `add`, which also takes candidates from sessions.

replay needs the profile's `replay` command, in which {tests} is the test files the fix adds or changes that
match the profile's replay_globs (default: its test_globs; narrow them when those also match fixtures). It
installs the repository at the start commit in a container (network on), or starts from an installed image
repo_profile.py or an earlier replay kept (its docstring says when one is reused), then in fresh containers
with no network runs that command on three kinds of tree, each the start commit with the fix's test files:
  start       no other change; the tests should fail.
  fix         with the fix's other changes; the tests should pass.
  attempt     with the other changes of an earlier attempt (--attempt REV: a pull request's first commit, a
              closed pull request's head). Fetch it into relai/work/screening/<key>/repo.git first, under
              refs/attempts/, which later fetches leave alone.
It runs the fix first. When the fix passes, every other run is stopped after 10 times the fix's run time
(at least 120 s, at most replay_timeout_sec), so tests that hang without the fix do not wait out the full
limit. A run that is stopped is recorded as timed out, which is neither a pass nor a failure. It records
each exit code and keeps the full output under relai/work/screening/<key>/logs/<id>/. An exit code does not
say why tests failed: read the log before relying on it.

case records one behavior the hidden tests would grade and where it is determined: request, docs,
existing-test, start-code, review (first decided in review) or nothing. `verdict keep` refuses (exit 1) while a
case determined by review or nothing has no resolution (the coding-evals skill, sources.md).

Writes only that record and relai/work/screening/. replay runs the repository's own code, only inside
containers, which it removes. Calls no model.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import DEFAULT_TEST_GLOBS, REPO_KEY_RE, exit_on_sigterm, fail, is_test_path, load_json, load_profile, relai_root
from controls import Engine, Stoppable, default_jobs, find_engine, warn_contention
from repo_profile import branch_tip, checkout, git, installed, source_repo

DETERMINED_BY = ("request", "docs", "existing-test", "start-code", "review", "nothing")
UNDETERMINED = ("review", "nothing")
RESOLUTIONS = ("stated-in-request", "case-dropped")
DECISIONS = ("keep", "reserve", "drop")
STATES = {"keep": "kept", "reserve": "reserved", "drop": "dropped"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
REF_PATTERNS = (re.compile(r"^Merge pull request #(\d+)"), re.compile(r"\(#(\d+)\)\s*$"))
MIN_LIMIT_AFTER_FIX = 120
LIMIT_TIMES_FIX = 10
PATCH_OPTIONS = ("--binary", "--no-ext-diff", "--no-color", "--no-renames", "--unified=3", "--src-prefix=a/",
                 "--dst-prefix=b/")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record_path(relai_dir: Path, key: str) -> Path:
    return relai_dir / "records" / "eval" / "screening" / f"{key}.json"


_RECORD_LOCK = threading.Lock()


@contextmanager
def record(relai_dir: Path, key: str, write: bool = True):
    """The screening record, locked while a command reads or changes it."""
    path = record_path(relai_dir, key)
    lock_path = relai_dir / "work" / "screening" / key / "record.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    import fcntl
    with _RECORD_LOCK, open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load_json(path) if path.is_file() else {"repo": key, "scans": [], "candidates": []}
        yield data
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def find(data: dict, candidate_id: str) -> dict:
    for candidate in data["candidates"]:
        if candidate["id"] == candidate_id:
            return candidate
    fail(f"no candidate {candidate_id!r} in the record of {data['repo']}")


def test_globs(relai_dir: Path, key: str) -> list[str]:
    profile, problems = load_profile(relai_dir, key)
    if problems:
        fail("; ".join(problems))
    return profile.get("test_globs") or list(DEFAULT_TEST_GLOBS)


def changed(git_dir: Path, start: str, fix: str) -> list[tuple[str, str, int]]:
    """(status, path, changed lines) per file between two commits; a rename counts as its new path."""
    lines = {}
    for row in git("diff", "--numstat", "--no-renames", "-z", start, fix, cwd=git_dir).split("\0"):
        parts = row.split("\t")
        if len(parts) == 3 and parts[2]:
            lines[parts[2]] = sum(int(n) for n in parts[:2] if n.isdigit())
    out, fields = [], git("diff", "--name-status", "--no-renames", "-z", start, fix, cwd=git_dir).split("\0")
    for index in range(0, len(fields) - 1, 2):
        out.append((fields[index][0], fields[index + 1], lines.get(fields[index + 1], 0)))
    return out


def shape_from_files(files: list[tuple[str, str, int]], globs: list[str]) -> dict:
    return {"tests": sorted(path for _, path, _ in files if is_test_path(path, globs)),
            "deleted_tests": sorted(path for status, path, _ in files if status == "D" and is_test_path(path, globs)),
            "sources": sorted(path for _, path, _ in files if not is_test_path(path, globs)),
            "lines": sum(count for _, _, count in files)}


def describe(git_dir: Path, start: str, fix: str, globs: list[str]) -> dict:
    return shape_from_files(changed(git_dir, start, fix), globs)


def scanned_changes(git_dir: Path, head: str, span: list[str]) -> list[tuple[str, str, str, str, list]]:
    """Every first-parent commit on head in one git log call, with its changed files against its first parent."""
    tokens = git("log", "-z", "--first-parent", "-m", "--no-renames", "--raw", "--numstat",
                 "--format=%x00COMMIT%x1f%H%x1f%P%x1f%cI%x1f%s%x00", *span, head, cwd=git_dir).split("\0")
    commits, current, statuses, lines, index = [], None, [], {}, 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("COMMIT\x1f"):
            if current is not None:
                commits.append((*current, [(status, path, lines.get(path, 0)) for status, path in statuses]))
            _, fix, parents, date, subject = token.split("\x1f", 4)
            current, statuses, lines = (fix, parents, date, subject), [], {}
            index += 1
            continue
        cleaned = token.lstrip("\n")
        if cleaned.startswith(":"):
            parts = cleaned.split()
            if len(parts) >= 5 and index + 1 < len(tokens):
                statuses.append((parts[4][0], tokens[index + 1]))
                index += 2
                continue
        elif "\t" in cleaned:
            parts = cleaned.split("\t", 2)
            if len(parts) == 3 and parts[2]:
                lines[parts[2]] = sum(int(n) for n in parts[:2] if n.isdigit())
        index += 1
    if current is not None:
        commits.append((*current, [(status, path, lines.get(path, 0)) for status, path in statuses]))
    return commits


def reference(subject: str) -> str | None:
    for pattern in REF_PATTERNS:
        if match := pattern.search(subject):
            return f"#{match.group(1)}"
    return None


def new_candidate(start: str, fix: str, subject: str, date: str, merge: bool, shape: dict, taken: set[str],
                  candidate_id: str | None = None, ref: str | None = None) -> dict:
    ref = ref or reference(subject)
    number = re.fullmatch(r"[#!]?(\d+)", ref or "")
    numbered = f"pr-{number.group(1)}" if number else None
    candidate_id = candidate_id or (numbered if numbered and numbered not in taken else f"c-{fix[:10]}")
    return {"id": candidate_id, "ref": ref, "subject": subject, "start": start, "fix": fix, "fix_date": date[:10],
            "merge_commit": merge, **shape, "state": "inventoried", "replays": {}, "cases": [], "verdict": None}


def inventory(args, relai_dir: Path) -> int:
    globs = test_globs(relai_dir, args.key)
    git_dir = source_repo(relai_dir, args.key, fetch=not args.no_fetch)
    span = [f"--since={args.since}"] if args.since else []
    span += [f"--until={args.until}"] if args.until else []
    branch, head = branch_tip(relai_dir, args.key, git_dir, args.branch)
    commits = scanned_changes(git_dir, head, span)
    counts = {"scanned": 0, "added": 0, "already_recorded": 0, "no_tests": 0, "only_tests": 0, "too_many_files": 0}
    with record(relai_dir, args.key) as data:
        known = {candidate["fix"] for candidate in data["candidates"]}
        taken = {candidate["id"] for candidate in data["candidates"]}
        for fix, parents, date, subject, files in commits:
            if not parents:
                continue
            counts["scanned"] += 1
            if fix in known:
                counts["already_recorded"] += 1
                continue
            start = parents.split()[0]
            shape = shape_from_files(files, globs)
            if len(shape["tests"]) == len(shape["deleted_tests"]):
                counts["no_tests"] += 1
            elif not shape["sources"]:
                counts["only_tests"] += 1
            elif args.max_files and len(shape["tests"]) + len(shape["sources"]) > args.max_files:
                counts["too_many_files"] += 1
            else:
                candidate = new_candidate(start, fix, subject, date, len(parents.split()) > 1, shape, taken)
                data["candidates"].append(candidate)
                taken.add(candidate["id"])
                counts["added"] += 1
        data["scans"].append({"at": now(), "branch": branch, "head": head,
                              "since": args.since, "until": args.until, "max_files": args.max_files, **counts})
    print(f"{args.key}: scanned {counts['scanned']} changes on {branch}, added {counts['added']} candidates "
          f"({counts['already_recorded']} already recorded; skipped {counts['no_tests']} with no test change, "
          f"{counts['only_tests']} with only test changes, {counts['too_many_files']} over --max-files)")
    print(f"wrote {record_path(relai_dir, args.key)}")
    return 0


def candidate_range(git_dir: Path, start_rev: str, fix_rev: str) -> tuple[str, str, str, str, bool]:
    try:
        start, fix = (git("rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}", cwd=git_dir).strip()
                      for rev in (start_rev, fix_rev))
        git("merge-base", "--is-ancestor", start, fix, cwd=git_dir)
    except RuntimeError as exc:
        fail(f"--start must be a commit the fix descends from ({exc})")
    info = git("log", "-1", "--format=%P%x1f%cI%x1f%s", fix, cwd=git_dir)
    parents, date, subject = info.rstrip("\n").split("\x1f", 2)
    return start, fix, subject, date, len(parents.split()) > 1


def add_range(data: dict, git_dir: Path, globs: list[str], span: tuple, cid: str | None, ref: str | None) -> dict:
    start, fix, subject, date, merge = span
    taken = {candidate["id"] for candidate in data["candidates"]}
    if cid in taken:
        fail(f"the record already has a candidate {cid!r}")
    same = [candidate["id"] for candidate in data["candidates"] if (candidate["start"], candidate["fix"]) == (start, fix)]
    if same:
        fail(f"the record already has this range as {same[0]}")
    candidate = new_candidate(start, fix, subject, date, merge,
                              describe(git_dir, start, fix, globs), taken, cid, ref)
    data["candidates"].append(candidate)
    return candidate


def add(args, relai_dir: Path) -> int:
    globs = test_globs(relai_dir, args.key)
    git_dir = source_repo(relai_dir, args.key, fetch=not args.no_fetch)
    span = candidate_range(git_dir, args.start, args.fix)
    if args.id and not ID_RE.match(args.id):
        fail("--id must be a lowercase slug")
    with record(relai_dir, args.key) as data:
        candidate = add_range(data, git_dir, globs, span, args.id, args.ref)
    print(f"added {candidate['id']}: {len(candidate['tests'])} test file(s), {len(candidate['sources'])} other file(s)")
    return 0


def variant_tree(git_dir: Path, candidate: dict, rev: str | None, dest: Path, globs: list[str]) -> str | None:
    """The start commit with the fix's test files and, for a rev, that revision's other changes. Returns why the
    changes did not apply, or None."""
    start, fix = candidate["start"], candidate["fix"]
    checkout(git_dir, start, dest)
    problem = None
    if rev:
        merge_base = subprocess.run(["git", "merge-base", start, rev], cwd=git_dir, capture_output=True, text=True)
        base = merge_base.stdout.strip() or start
        paths = (candidate["sources"] if rev == fix else
                 [path for _, path, _ in changed(git_dir, base, rev)
                  if path not in candidate["tests"] and not is_test_path(path, globs)])
        if paths:
            patch = subprocess.run(["git", "diff", *PATCH_OPTIONS, base, rev, "--", *paths], cwd=git_dir,
                                   capture_output=True)
            if patch.returncode != 0:
                raise RuntimeError(f"git diff failed: {patch.stderr.decode(errors='replace').strip()[-400:]}")
            applied = subprocess.run(["git", "apply", "--3way", "--whitespace=nowarn"], cwd=dest, input=patch.stdout,
                                     capture_output=True)
            if applied.returncode != 0:
                problem = applied.stderr.decode(errors="replace").strip()[-400:] or "git apply failed"
    kept = [path for path in candidate["tests"] if path not in candidate["deleted_tests"]]
    if kept:
        git("checkout", fix, "--", *kept, cwd=dest)
    for path in candidate["deleted_tests"]:
        (dest / path).unlink(missing_ok=True)
    return problem


def is_file(path: Path) -> bool:
    return path.is_symlink() or path.is_file()


def tree_paths(root: Path) -> list[str]:
    """Every relative directory and file under root, parents before children."""
    found = []
    for current, dirs, files in os.walk(root, followlinks=False):
        rel = Path(current).relative_to(root)
        dirs.sort()
        for name in dirs:
            found.append((rel / name).as_posix())
        for name in sorted(files):
            found.append((rel / name).as_posix())
    return found


def write_git_files(git_dir: Path, wanted: dict[str, str], dest: Path) -> None:
    """Materialize {path: commit} into dest with one git cat-file --batch call."""
    by_commit: dict[str, list[str]] = {}
    for path, commit in wanted.items():
        by_commit.setdefault(commit, []).append(path)
    entries = []
    for commit, paths in by_commit.items():
        for first in range(0, len(paths), 300):
            listed = git("ls-tree", "-z", commit, "--", *paths[first:first + 300], cwd=git_dir)
            for item in listed.split("\0"):
                if "\t" in item:
                    info, path = item.split("\t", 1)
                    mode, kind, obj = info.split()
                    if kind == "blob":
                        entries.append((path, mode, obj))
    if not entries:
        return
    batch = subprocess.run(["git", "-C", str(git_dir), "cat-file", "--batch"],
                           input="".join(f"{obj}\n" for _, _, obj in entries).encode(),
                           capture_output=True, check=True).stdout
    view, offset = memoryview(batch), 0
    for path, mode, _obj in entries:
        newline = batch.index(b"\n", offset)
        size = int(bytes(view[offset:newline]).split()[2])
        body = newline + 1
        data = bytes(view[body:body + size])
        offset = body + size + 1
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.is_file():
            target.unlink()
        if mode == "120000":
            os.symlink(data.decode("utf-8", errors="surrogateescape"), target)
        else:
            target.write_bytes(data)
            target.chmod(0o755 if mode == "100755" else 0o644)


def variant_overlay(git_dir: Path, image_commit: str, candidate: dict, rev: str | None, dest: Path,
                    globs: list[str]) -> tuple[str | None, list[str], list[str]]:
    """Build a sparse overlay in dest holding only the files that differ from image_commit, plus paths to remove."""
    start, fix = candidate["start"], candidate["fix"]
    kept = [path for path in candidate["tests"] if path not in candidate["deleted_tests"]]
    if rev in (None, fix):
        wanted: dict[str, str] = {}
        removed: set[str] = set()
        if image_commit != start:
            for status, path, _ in changed(git_dir, image_commit, start):
                if status == "D":
                    removed.add(path)
                else:
                    wanted[path] = start
        if rev == fix:
            sources = set(candidate["sources"])
            for status, path, _ in changed(git_dir, start, fix):
                if path in sources:
                    if status == "D":
                        removed.add(path)
                        wanted.pop(path, None)
                    else:
                        wanted[path] = fix
                        removed.discard(path)
        for path in kept:
            wanted[path] = fix
            removed.discard(path)
        for path in candidate["deleted_tests"]:
            removed.add(path)
            wanted.pop(path, None)
        dest.mkdir(parents=True, exist_ok=True)
        write_git_files(git_dir, wanted, dest)
        return None, sorted(removed), tree_paths(dest)
    work = dest.parent / f".work-{dest.name}"
    problem = variant_tree(git_dir, candidate, rev, work, globs)
    if problem:
        shutil.rmtree(work, ignore_errors=True)
        return problem, [], []
    merge_base = subprocess.run(["git", "merge-base", start, rev], cwd=git_dir,
                                capture_output=True, text=True).stdout.strip() or start
    touched = {path for _, path, _ in changed(git_dir, image_commit, start)} if image_commit != start else set()
    touched |= {path for _, path, _ in changed(git_dir, merge_base, rev)} | set(candidate["tests"])
    dest.mkdir(parents=True, exist_ok=True)
    removed_list = []
    for path in sorted(touched):
        src = work / path
        if is_file(src):
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if src.is_symlink():
                os.symlink(os.readlink(src), target)
            else:
                shutil.copy2(src, target)
        else:
            removed_list.append(path)
    shutil.rmtree(work, ignore_errors=True)
    return None, removed_list, tree_paths(dest)


def chown_in(engine, name: str, workspace: str, user: str, paths: list[str]) -> None:
    """Change ownership of only the copied overlay paths in the container, leaving installed dependencies untouched."""
    if not paths or user in ("root", "0"):
        return
    for first in range(0, len(paths), 300):
        quoted = " ".join(shlex.quote(f"./{path}") for path in paths[first:first + 300])
        engine.run(name, f"cd {shlex.quote(workspace)} && chown -h {shlex.quote(user)} {quoted}")


def remove_from(engine, name: str, workspace: str, paths: list[str], with_empty_parents: bool = False) -> None:
    """Delete these workspace paths in the container; with_empty_parents also drops folders that leaves empty,
    so a path that was a folder can become a file."""
    for first in range(0, len(paths), 300):
        quoted = " ".join(shlex.quote(path) for path in paths[first:first + 300])
        script = f"cd {shlex.quote(workspace)} && rm -rf -- {quoted}"
        if with_empty_parents:
            script += f'; for path in {quoted}; do rmdir -p -- "$(dirname -- "$path")" 2>/dev/null; done; true'
        engine.run(name, script)


def removed_paths(tree: Path) -> list[str]:
    status = git("status", "--porcelain", "--no-renames", "-z", cwd=tree).split("\0")
    return [entry[3:] for entry in status if "D" in entry[:2]]


def run_variant(engine, image: str, image_commit: str, git_dir: Path, profile: dict, candidate: dict,
                label: str, rev: str | None, command: str, limit: float, scratch: Path, logs: Path,
                relai_dir: Path) -> dict:
    workspace, user = profile["workspace"], profile["user"]
    tree = scratch / label
    problem, removed, copied = variant_overlay(git_dir, image_commit, candidate, rev, tree, profile["test_globs"])
    result = {"rev": rev or candidate["start"], "applied": problem is None, "exit": None, "seconds": 0.0,
              "timed_out": False}
    if problem:
        result["detail"] = problem
        return result
    name = engine.start(image, env=profile["env"])
    try:
        began = time.monotonic()
        if removed:
            remove_from(engine, name, workspace, removed, with_empty_parents=True)
        files_in_overlay = [path for path in copied if is_file(tree / path)]
        if files_in_overlay:
            remove_from(engine, name, workspace, files_in_overlay)
        engine.copy(name, tree, workspace)
        chown_in(engine, name, workspace, user, copied)
        ran = time.monotonic()
        code, output = engine.run(name, command, user=user, workdir=workspace, timeout=limit)
        spent = time.monotonic() - ran
        log = logs / f"{label}.log"
        log.write_text(output, encoding="utf-8")
        result.update({"exit": code, "seconds": round(time.monotonic() - began, 1), "spent": spent,
                       "timed_out": code is None, "limit_sec": limit, "log": log.relative_to(relai_dir).as_posix()})
        return result
    finally:
        engine.remove(name)


def replay_candidate(engine, relai_dir: Path, key: str, profile: dict, git_dir: Path, candidate: dict,
                     attempts: list[tuple[str, str]], at_once: int, several: bool) -> tuple[bool, list[str]]:
    tests = [path for path in candidate["tests"] if path not in candidate["deleted_tests"]
             and is_test_path(path, profile["replay_globs"])]
    command = profile["replay"].replace("{tests}", " ".join(shlex.quote(path) for path in tests))
    logs = relai_dir / "work" / "screening" / key / "logs" / candidate["id"]
    logs.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="relai-screen-"))
    results, limit, lines = {}, profile["replay_timeout_sec"], []
    prefix = f"{candidate['id']} " if several else ""
    try:
        image, image_commit, install = installed(engine, relai_dir, key, profile, git_dir, candidate["start"])
        if install.get("reused_from"):
            lines.append(f"{prefix}install: reused the image installed {install['reused_from']}")
        fix_result = run_variant(engine, image, image_commit, git_dir, profile, candidate, "fix", candidate["fix"],
                                 command, limit, scratch, logs, relai_dir)
        spent = fix_result.pop("spent", 0.0)
        if fix_result["exit"] == 0:
            limit = min(limit, max(MIN_LIMIT_AFTER_FIX, LIMIT_TIMES_FIX * spent))
        results["fix"] = fix_result
        rest = [("start", None), *attempts]
        if at_once <= 1 or len(rest) <= 1:
            for label, rev in rest:
                entry = run_variant(engine, image, image_commit, git_dir, profile, candidate, label, rev, command,
                                    limit, scratch, logs, relai_dir)
                entry.pop("spent", None)
                results[label] = entry
        else:
            with ThreadPoolExecutor(max_workers=min(len(rest), at_once)) as pool:
                futures = {pool.submit(run_variant, engine, image, image_commit, git_dir, profile, candidate, label,
                                       rev, command, limit, scratch, logs, relai_dir): label for label, rev in rest}
                for future in futures:
                    entry = future.result()
                    entry.pop("spent", None)
                    results[futures[future]] = entry
        for label, _rev in [("fix", candidate["fix"]), *rest]:
            result = results[label]
            shown = ("changes did not apply" if not result["applied"] else f"timed out at {round(result['limit_sec'])} s"
                     if result["timed_out"] else f"exit {result['exit']}")
            lines.append(f"{prefix}{label}: {shown} ({result['seconds']} s)")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    start_fails = results["start"]["exit"] not in (0, None)
    fix_passes = results["fix"]["exit"] == 0
    with record(relai_dir, key) as data:
        stored = find(data, candidate["id"])
        stored["replays"].update(results)
        stored["replayed"] = {"at": now(), "command": command, "start_fails": start_fails, "fix_passes": fix_passes,
                              "start_timed_out": results["start"]["timed_out"]}
        if stored["state"] == "inventoried":
            stored["state"] = "replayed"
    for label, result in results.items():
        if result["timed_out"]:
            lines.append(f"notice: {prefix}{label} did not finish in {round(result['limit_sec'])} s, so its result is "
                         f"unknown; read {result['log']}. Tests that hang need a deadline before they can grade")
    if not start_fails and not results["start"]["timed_out"]:
        lines.append(f"notice: {prefix}the fix's tests do not fail at the start, so they do not show the reported behavior")
    if not fix_passes:
        lines.append(f"notice: {prefix}the fix's tests do not pass with the fix here; check the install and the replay command")
    for label, result in results.items():
        if label.startswith("attempt-") and result["exit"] == 0:
            lines.append(f"notice: {prefix}{label} passes the fix's tests, so they do not catch what was corrected after it")
    return start_fails and fix_passes, lines


def replay(args, relai_dir: Path) -> int:
    profile, problems = load_profile(relai_dir, args.key)
    if problems or not profile.get("replay"):
        fail("replay needs relai/repos/<key>/profile.toml with a `replay` command"
             + (": " + "; ".join(problems) if problems else ""))
    ids = [args.id] if isinstance(args.id, str) else list(args.id)
    if args.attempt and len(ids) > 1:
        fail("--attempt applies to one candidate; give one id with it")
    git_dir = source_repo(relai_dir, args.key, fetch=False)
    with record(relai_dir, args.key, write=False) as data:
        candidates = [dict(find(data, cid)) for cid in ids]
    for candidate in candidates:
        tests = [path for path in candidate["tests"] if path not in candidate["deleted_tests"]
                 and is_test_path(path, profile["replay_globs"])]
        if not tests:
            fail(f"none of the test files {candidate['id']} changes matches the profile's replay_globs, so there is "
                 "nothing to run")
    attempts = []
    for rev in args.attempt or []:
        try:
            sha = git("rev-parse", "--verify", f"{rev}^{{commit}}", cwd=git_dir).strip()
        except RuntimeError:
            fail(f"{rev} is not a commit in {git_dir}; fetch it there first, under refs/attempts/")
        attempts.append((f"attempt-{sha[:12]}", sha))
    raw_engine = find_engine(args.engine)
    jobs = getattr(args, "jobs", None)
    at_once = jobs if jobs and jobs > 0 else (
        default_jobs(raw_engine, {"cpus": None, "memory_mb": None}) if isinstance(raw_engine, Engine) else 1)
    several = len(candidates) > 1
    warn_contention("replay", min(at_once, len(candidates) if several else 1 + len(attempts)), raw_engine)
    if not several:
        engine = Stoppable(raw_engine) if at_once > 1 and len(attempts) >= 1 else raw_engine
        try:
            ok, lines = replay_candidate(engine, relai_dir, args.key, profile, git_dir, candidates[0], attempts,
                                         at_once, False)
        except BaseException:
            if isinstance(engine, Stoppable):
                engine.stop()
            raise
        for line in lines:
            print(line, flush=True)
        return 0 if ok else 1
    engine = Stoppable(raw_engine) if at_once > 1 else raw_engine
    outcomes = {}
    pool = ThreadPoolExecutor(max_workers=min(len(candidates), max(1, at_once)))
    try:
        per_candidate = max(1, at_once // len(candidates))
        futures = {pool.submit(replay_candidate, engine, relai_dir, args.key, profile, git_dir, candidate, [],
                               per_candidate, True): candidate["id"] for candidate in candidates}
        for future in futures:
            outcomes[futures[future]] = future.result()
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        if isinstance(engine, Stoppable):
            engine.stop()
        raise
    pool.shutdown()
    all_ok = True
    for candidate in candidates:
        ok, lines = outcomes[candidate["id"]]
        all_ok = all_ok and ok
        for line in lines:
            print(line, flush=True)
    return 0 if all_ok else 1


def case(args, relai_dir: Path) -> int:
    if args.determined_by in UNDETERMINED and args.resolution is None:
        print("notice: nothing at the start commit determines this behavior; `verdict keep` needs --resolution")
    entry = {"behavior": args.behavior, "determined_by": args.determined_by, "evidence": args.evidence,
             "resolution": args.resolution}
    with record(relai_dir, args.key) as data:
        cases = find(data, args.id)["cases"]
        if args.number is None:
            cases.append(entry)
        elif 1 <= args.number <= len(cases):
            cases[args.number - 1] = entry
        else:
            fail(f"{args.id} has {len(cases)} case(s)")
        print(f"{args.id}: case {args.number or len(cases)} of {len(cases)} recorded")
    return 0


def set_design(candidate: dict, entry: dict) -> None:
    cid = candidate["id"]
    required = {"instruction", "request", "behavior"}
    optional = {"origin", "kind", "category", "criterion", "evidence", "notes"}
    if candidate.get("task"):
        fail(f"{cid} already has a task; edit that task directly")
    if not isinstance(entry, dict) or not required <= entry.keys():
        fail(f"{cid}: supply instruction, request and behavior")
    extra = entry.keys() - required - optional - {"public", "scope"}
    if extra:
        fail(f"{cid}: unknown design fields {sorted(extra)}")
    for name in (required | optional) & entry.keys():
        if not isinstance(entry[name], str) or not entry[name].strip():
            fail(f"{cid}: {name} must be nonempty text")
    if entry["request"] not in ("verbatim", "symptom"):
        fail(f"{cid}: request must be verbatim or symptom")
    if "public" in entry and not isinstance(entry["public"], bool):
        fail(f"{cid}: public must be true or false")
    scope = entry.get("scope")
    if "scope" in entry and not (isinstance(scope, list) and scope and
                                 all(isinstance(g, str) and g.strip() for g in scope)):
        fail(f"{cid}: scope must be a nonempty list of globs")
    candidate["design"] = entry


def set_verdict(candidate: dict, decision: str, reason: str, by: str) -> bool:
    open_cases = [str(number) for number, entry in enumerate(candidate["cases"], 1)
                  if entry["determined_by"] in UNDETERMINED and not entry["resolution"]]
    if decision == "keep" and open_cases:
        print(f"refused: case(s) {', '.join(open_cases)} grade behavior that nothing at the start commit "
              "determines; resolve each case or drop the candidate (coding-evals sources.md)", file=sys.stderr)
        return False
    candidate["verdict"] = {"decision": decision, "reason": reason, "by": by, "at": now()}
    candidate["state"] = STATES[decision]
    return True


def design(args, relai_dir: Path) -> int:
    """Record author decisions for one or more candidates, without changing selection or approval."""
    try:
        designs = load_json(Path(args.file))
    except (ValueError, OSError) as exc:
        fail(str(exc))
    if not isinstance(designs, dict) or not designs:
        fail("design needs a JSON object keyed by candidate id")
    with record(relai_dir, args.key) as data:
        for cid, entry in designs.items():
            set_design(find(data, cid), entry)
    print(f"Recorded designs for {', '.join(designs)}")
    return 0


def verdict(args, relai_dir: Path) -> int:
    with record(relai_dir, args.key) as data:
        candidate = find(data, args.id)
        if not set_verdict(candidate, args.decision, args.reason, args.by):
            return 1
    print(f"{args.id}: {candidate['state']}")
    return 0


def show(args, relai_dir: Path) -> int:
    with record(relai_dir, args.key, write=False) as data:
        print(json.dumps(find(data, args.id), indent=2))
    return 0


def status(args, relai_dir: Path) -> int:
    with record(relai_dir, args.key, write=False) as data:
        candidates = data["candidates"]
    states = ("inventoried", "replayed", *STATES.values())
    print(f"{args.key}: {len(candidates)} candidates; "
          + ", ".join(f"{sum(c['state'] == state for c in candidates)} {state}" for state in states))
    for candidate in candidates:
        replayed = candidate.get("replayed")
        start = "" if not replayed else ("times out" if replayed.get("start_timed_out")
                                         else "fails" if replayed["start_fails"] else "passes")
        checks = "" if not replayed else (f" start {start}, "
                                          f"fix {'passes' if replayed['fix_passes'] else 'fails'};")
        reason = f" {candidate['verdict']['reason']}" if candidate["verdict"] else ""
        print(f"  {candidate['id']} [{candidate['state']}] {candidate['fix_date']} {candidate['subject'][:70]};"
              f"{checks}{reason}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("key", help="a key of [coding_evals].repos")
    parser.add_argument("--relai-dir")
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("inventory")
    sub.add_argument("--since")
    sub.add_argument("--until")
    sub.add_argument("--max-files", type=int)
    sub.add_argument("--branch")
    sub.add_argument("--no-fetch", action="store_true")
    sub = commands.add_parser("add")
    sub.add_argument("--start", required=True)
    sub.add_argument("--fix", required=True)
    sub.add_argument("--id")
    sub.add_argument("--ref")
    sub.add_argument("--no-fetch", action="store_true")
    sub = commands.add_parser("replay")
    sub.add_argument("id", nargs="+")
    sub.add_argument("--attempt", action="append")
    sub.add_argument("--jobs", type=int)
    sub.add_argument("--engine")
    sub = commands.add_parser("case")
    sub.add_argument("id")
    sub.add_argument("--behavior", required=True)
    sub.add_argument("--determined-by", required=True, choices=DETERMINED_BY)
    sub.add_argument("--evidence", required=True)
    sub.add_argument("--resolution", choices=RESOLUTIONS)
    sub.add_argument("--number", type=int)
    sub = commands.add_parser("verdict")
    sub.add_argument("id")
    sub.add_argument("decision", choices=DECISIONS)
    sub.add_argument("--reason", required=True)
    sub.add_argument("--by", default="builder")
    commands.add_parser("design").add_argument("file")
    commands.add_parser("show").add_argument("id")
    commands.add_parser("status")
    args = parser.parse_args()
    if not REPO_KEY_RE.match(args.key):
        parser.error(f"{args.key!r} is not a repository key")
    if not shutil.which("git"):
        fail("git is not on PATH")
    exit_on_sigterm()
    relai_dir = relai_root(args.relai_dir)
    handlers = {"inventory": inventory, "add": add, "replay": replay, "case": case, "design": design, "verdict": verdict,
                "show": show, "status": status}
    try:
        return handlers[args.command](args, relai_dir)
    except RuntimeError as exc:
        fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
