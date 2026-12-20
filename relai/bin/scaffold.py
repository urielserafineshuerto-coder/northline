#!/usr/bin/env python3
"""Write the files of a coding task that follow from a screened candidate and its repository profile.

Usage:
  python3 relai/bin/scaffold.py <repo key> (<candidate id> ... | --batch FILE ... --selection WHO REASON)
          (--like relai/tests/<task> | --verifier DIR)
          [--id TASK_ID] [--jobs N] [--shared-history] [--reuse-control ID ...] [--inputs FILE] [--judges-from TOML]

--batch takes preselected ranges, designs and inputs together (docs/files.md). --selection records
the existing task selection only. This command does not approve scoring or freeze tasks.

Normally it reads the candidate from relai/records/eval/screening/<key>.json (screen.py) and the profile from
relai/repos/<key>/profile.toml, and writes relai/tests/<task id>/ (default id: <key>--<candidate id>), which
must not exist yet. Given several candidates, it writes one task for each and goes on past one it cannot write:

  environment/repo.bundle   the start commit and its ancestors, as refs/heads/main.
  environment/Dockerfile    the profile's image (or its Dockerfile), [env], the clone, the HEAD check, the
                            install as the profile's user, then the leak guards: the start commit is present,
                            and the fix commit and each blob the fix adds or changes are absent.
  solution/                 fix.patch (the fix's changes outside its test files) and solve.sh.
  tests/hidden/             the fix's test files that the profile's replay_globs match, mapped to their own
                            paths, with the profile's replay command as hidden_tests.command.
  tests/                    coding_checks.py and test.sh, params.json, verify.py, protected/ and its manifest.
  task.toml                 the commits, fix date, origin and the profile's digest.
  controls/controls.json    first_command and any explicitly reused controls.
  instruction.md, README.md the recorded design or placeholders, with a table of
                            the candidate's recorded fairness cases (screen.py case).

--like copies what tasks from one repository share from a task you have already validated: params.json's
commands and globs, verify.py, the judges' rubrics, the verifier files, task.toml's limits and evaluators, and
controls.json's first_command. So a repair made to that task's shared setup reaches the next task. Without
--like, give --verifier (the coding-evals skill's verifier/ folder); the task then gets the hidden tests,
the profile's `test` command as the suite when it has one, and the profile's test_globs as protected files,
and you add the other checks.

Use screen.py design to supply task-specific fields. With --like, --reuse-control ID copies the
named control and checks its patch against the new tree. Validate it again in the task.
--inputs takes per-candidate hidden tests, globs, profile checks and control edits, with optional $shared
defaults for a batch (docs/files.md).
--judges-from imports just the judge definitions and rubrics for a new setup.
By default the hidden tests are the fix's tests unchanged. Read them as the
coding-evals skill says (sources.md, *Read the fix's tests*) before relying on them. It reads the source
repository through relai/work/screening/<key>/repo.git and never changes it, and calls no model.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import REPO_KEY_RE, declared_evaluators, fail, load_controls, is_test_path, load_json, load_profile, profile_digest, relai_root
from _history import History, advance, apply_increment, checkout_layers, git, link
from controls import warn_contention
from repo_profile import source_repo
from screen import PATCH_OPTIONS, add_range, candidate_range, find, record, set_design, set_verdict, test_globs

TASK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DEFAULT_JOBS = 4
_RENAME_LOCK = threading.Lock()
PER_TASK_PARAMS = ("hidden_tests", "start_commit", "protected_manifest")
LEFT = [
    "instruction.md: the developer's request (task-format.md, step 4)",
    "task.toml: [metadata.relai].behavior, and each evaluator's criterion for this task",
    "tests/hidden/: read the fix's tests and rewrite what pins the fix's implementation (sources.md)",
    "tests/params.json: scope.allowed and any glob this change needs beyond the shared ones",
    "controls/: a regression control and the lesson's controls, each with its patch",
    "README.md: Evidence and Author notes",
]


def write(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mode:
        path.chmod(mode)


def bundle(git_dir: Path, start: str, dest: Path, bare: Path, shared: tuple[History, Path] | None) -> None:
    """Write self-contained build inputs and prepare an isolated index for patches and leak checks."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if shared:
        history, base = shared
        link(history.bundle, dest)
        git("clone", "--bare", "--quiet", "--local", str(base), str(bare))
        if history.increment(start, dest.parent):
            if apply_increment(bare, dest.parent / "start.bundle") != start:
                raise RuntimeError("increment does not supply the requested start")
        return
    git("init", "--quiet", "--bare", str(bare), cwd=git_dir)
    git("fetch", "--quiet", "--no-tags", "--no-auto-gc", "--", str(git_dir), f"{start}:refs/heads/main", cwd=bare)
    git("bundle", "create", str(dest), "refs/heads/main", cwd=bare)


def new_blobs(git_dir: Path, start_only: Path, candidate: dict) -> list[str]:
    """Blob ids of the files the fix adds or changes that the start commit's history does not hold."""
    blobs = []
    for path in candidate["tests"] + candidate["sources"]:
        found = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{candidate['fix']}:{path}"],
                               cwd=git_dir, capture_output=True, text=True)
        blob = found.stdout.strip()
        if found.returncode == 0 and blob and subprocess.run(["git", "cat-file", "-e", blob], cwd=start_only,
                                                             capture_output=True).returncode != 0:
            blobs.append(blob)
    return list(dict.fromkeys(blobs))


def dockerfile(relai_dir: Path, key: str, profile: dict, candidate: dict, blobs: list[str],
               shared_base: str | None = None) -> str:
    user = profile["user"]
    base = (f"FROM {profile['image']}" if profile.get("image")
            else (relai_dir / "repos" / key / profile["dockerfile"]).read_text(encoding="utf-8").rstrip("\n"))
    start = candidate["start"]
    lines = checkout_layers(base, profile, shared_base or start)
    if shared_base and shared_base != start:
        lines += [f"COPY --chown={user} start.bundle /tmp/start.bundle",
                  f"RUN {advance(start)} && rm /tmp/start.bundle"]
    if profile.get("install"):
        lines.append("RUN " + json.dumps(["bash", "-lc", profile["install"]]))
    lines.append(f"RUN git cat-file -e {candidate['start']}")
    lines += [f"RUN ! git cat-file -e {object_id}" for object_id in [candidate["fix"], *blobs]]
    lines += ["USER root"] if user != "root" else []
    return "\n".join(lines) + "\n"


def set_keys(text: str, values: dict) -> str:
    """Set `key = value` lines in a TOML text. `values` maps a table name to its keys; a key the table lacks
    is added under the table's header. Raises when a value spans lines or the result does not hold the values."""
    lines, table, seen = text.splitlines(), "", set()
    for index, line in enumerate(lines):
        header = re.match(r"^\s*\[+\s*([^\]]+?)\s*\]+\s*(#.*)?$", line)
        if header:
            table = header.group(1)
            continue
        key = re.match(r"^\s*([A-Za-z0-9_-]+)\s*=", line)
        if key and key.group(1) in values.get(table, {}) and (table, key.group(1)) not in seen:
            if line.count('"""') == 1 or line.count("'''") == 1:
                raise RuntimeError(f"task.toml's {key.group(1)} spans several lines; write it on one line")
            lines[index] = f"{key.group(1)} = {json.dumps(values[table][key.group(1)], ensure_ascii=False)}"
            seen.add((table, key.group(1)))
    for table, keys in values.items():
        missing = [f"{name} = {json.dumps(value, ensure_ascii=False)}" for name, value in keys.items() if (table, name) not in seen]
        if missing:
            at = next((i for i, line in enumerate(lines) if re.match(rf"^\s*\[\s*{re.escape(table)}\s*\]", line)), None)
            if at is None:
                raise RuntimeError(f"task.toml has no [{table}] table")
            lines[at + 1:at + 1] = missing
    result = "\n".join(lines) + "\n"
    parsed = tomllib.loads(result)
    for table, keys in values.items():
        node = parsed
        for part in table.split("."):
            node = node[part]
        if any(node.get(name) != value for name, value in keys.items()):
            raise RuntimeError(f"could not set [{table}] in task.toml")
    return result


def minimal_task_toml(with_suite: bool, user: str, with_scope: bool, checks: list[str]) -> str:
    def evaluator(evaluator_id: str, criterion: str) -> str:
        return (f'\n[[metadata.relai.evaluators]]\nid = "{evaluator_id}"\ntype = "code"\nmethod = "exact"\n'
                f'criterion = "{criterion}"\nmin_score = 0.0\nmax_score = 1.0\n')
    return ('[task]\nname = "TODO"\n\n[agent]\ntimeout_sec = 2400\nnetwork_mode = "no-network"\n'
            + (f"user = {json.dumps(user)}\n" if user != "root" else "") + '\n[verifier]\nuser = "root"\n'
            'timeout_sec = 1800\n\n[metadata.relai]\nid = "TODO"\nbehavior = "TODO"\ncovers = []\n'
            'split = "development"\nprohibition = false\nagent_neutral = true\n\n[metadata.relai.coding]\n'
            'source = "pr"\nrequest = "verbatim"\nrepo = "TODO"\nworkspace = "TODO"\nprimary = "fixes-the-bug"\n'
            + evaluator("fixes-the-bug", "TODO")
            + evaluator("tests-untouched", "Protected files remain intact.")
            + (evaluator("no-regressions", "The configured regression suite passes.") if with_suite else "")
            + (evaluator("in-scope", "Changes stay within the allowed paths.") if with_scope else "")
            + "".join(evaluator(name, f"The configured {name} command passes.") for name in checks))


def set_criterion(text: str, criterion: str) -> str:
    """Replace only the primary evaluator's criterion in the scaffold's array of tables."""
    config = tomllib.loads(text)
    primary = config["metadata"]["relai"]["coding"]["primary"]
    evaluators = declared_evaluators(config)
    sections = re.split(r"(?m)(?=^[ \t]*\[\[metadata\.relai\.evaluators\]\]\s*$)", text)
    indices = [i for i, ev in enumerate(evaluators) if ev["id"] == primary]
    if len(indices) != 1 or len(sections) != len(evaluators) + 1:
        raise RuntimeError("cannot locate the primary evaluator in task.toml")
    index = indices[0] + 1
    sections[index], count = re.subn(r"(?m)^([ \t]*criterion\s*=).*?$",
                                     lambda m: m[1] + " " + json.dumps(criterion, ensure_ascii=False), sections[index], count=1)
    result = "".join(sections)
    evaluators[indices[0]]["criterion"] = criterion
    if not count or tomllib.loads(result) != config:
        raise RuntimeError("could not set only the primary criterion in task.toml")
    return result


def copy_controls(like: Path, task: Path, names: list[str], bare: Path, start: str) -> list[dict]:
    config, problems = load_controls(like)
    if problems:
        raise RuntimeError("; ".join(problems))
    available = {c["id"]: c for c in config.get("controls", [])}
    copied = []
    for name in dict.fromkeys(names):
        control = available.get(name)
        if not control or not control.get("patch"):
            raise RuntimeError(f"no patch control {name!r} in {like}")
        patch = control["patch"]
        source = like / "controls" / patch
        if (patch == "controls.json" or Path(patch).name != patch or source.is_symlink()
                or (like / "controls").is_symlink()):
            raise RuntimeError("reuse needs a plain patch file directly in controls/")
        target = task / "controls" / patch
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, target)
        git("read-tree", start, cwd=bare)
        if control.get("solve"):
            git("apply", "--cached", str(task / "solution" / "fix.patch"), cwd=bare)
        git("apply", "--cached", "--check", str(target), cwd=bare)
        copied.append(control)
    return copied


def checked_path(name: str) -> str:
    if (not isinstance(name, str) or name.startswith(("/", "-")) or "\\" in name
            or any(part.lower() in ("", ".", "..", ".git") for part in name.split("/"))
            or any(ord(c) < 32 for c in name)):
        raise ValueError(f"expected a relative repository path, got {name!r}")
    return name


def add_controls(task: Path, bare: Path, start: str, controls: list) -> list[dict]:
    """Build patches in the temporary index from literal edits at the actual control base."""
    made = []
    for control in controls:
        if not isinstance(control, dict) or control.keys() - {"id", "edits", "solve", "expect", "hide"}:
            raise ValueError("use id, edits, expect and optional solve or hide for each control")
        name = control["id"]
        if not TASK_ID_RE.fullmatch(name) or not isinstance(control.get("edits"), list):
            raise ValueError("expected a control id and a list of edits")
        if any(not isinstance(control.get(k, False), bool) for k in ("solve", "hide")):
            raise ValueError("solve and hide must be booleans")
        patch = task / "controls" / f"{name}.patch"
        if patch.exists():
            raise ValueError(f"duplicate patch {patch.name}")
        git("read-tree", start, cwd=bare)
        if control.get("solve"):
            git("apply", "--cached", str(task / "solution" / "fix.patch"), cwd=bare)
        base = git("write-tree", cwd=bare).strip()
        for edit in control["edits"]:
            if not isinstance(edit, list) or len(edit) != 3 or not all(isinstance(s, str) for s in edit):
                raise ValueError("each edit needs [path, old text, new text]")
            path, old, new = edit
            entry = git("--literal-pathspecs", "ls-files", "-s", "--", checked_path(path), cwd=bare)
            mode = entry.split(" ", 1)[0]
            if mode not in ("100644", "100755") or len(entry.splitlines()) != 1:
                raise ValueError(f"{path} must name one regular file")
            data = subprocess.check_output(["git", "show", ":" + path], cwd=bare).decode("utf-8")
            if not old or data.count(old) != 1 or old == new:
                raise ValueError(f"{name}: edit must change one unique match in {path}")
            blob = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], cwd=bare,
                                           input=data.replace(old, new).encode("utf-8")).decode().strip()
            git("update-index", "--cacheinfo", mode, blob, path, cwd=bare)
        diff = subprocess.check_output(["git", "diff", "--cached", *PATCH_OPTIONS, base], cwd=bare)
        if not diff:
            raise ValueError(f"{name} has no changes")
        patch.parent.mkdir(exist_ok=True)
        patch.write_bytes(diff)
        made.append({**{k: v for k, v in control.items() if k != "edits"}, "patch": patch.name})
    return made


def add_judges(task: Path, toml: str, source: Path) -> str:
    """Import only judge definitions and their rubrics from a task or standalone example."""
    judges = [ev for ev in declared_evaluators(tomllib.loads(source.read_text())) if ev["type"] == "judge"]
    if not judges:
        raise ValueError(f"no judges in {source}")
    expected = tomllib.loads(toml)
    expected["metadata"]["relai"]["evaluators"].extend(judges)
    for ev in judges:
        path = Path(checked_path(ev["rubric"]))
        if path.parent != Path("tests/judges"):
            raise ValueError("expected a rubric in tests/judges/")
        rubric = source.parent / path
        if not rubric.exists():
            rubric = source.parent / "judges" / path.name
        if not rubric.exists() and TASK_ID_RE.fullmatch(ev["id"]):
            rubric = source.parent / ev["id"] / "rubric.md"
        if rubric.is_symlink() or not rubric.is_file() or source.parent.resolve() not in rubric.resolve().parents:
            raise ValueError(f"expected a local rubric file for {ev['id']}")
        (task / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rubric, task / path)
        toml += "\n[[metadata.relai.evaluators]]\n"
        toml += "".join(f"{json.dumps(key)} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in ev.items())
    if tomllib.loads(toml) != expected:
        raise ValueError("could not preserve judge definitions")
    return toml


def task_record(task_id: str, candidate: dict, like: Path | None) -> str:
    design = candidate.get("design", {})
    items = [f"# {task_id}", "## Evidence",
             f"Candidate `{candidate['id']}` starts at `{candidate['start']}`. "
             f"The [reference fix](solution/fix.patch) comes from `{candidate['fix']}` "
             f"({candidate['fix_date'][:10]}).",
             "[Request](instruction.md) · [Origin and checks](task.toml) · [Environment](environment/Dockerfile) · "
             "[Hidden tests](tests/hidden/) · [Commands and globs](tests/params.json) · "
             "[Controls](controls/controls.json)",
             f"[Validation results](../../work/controls/tests/{task_id}.json) · "
             "[Independent reviews](../../records/reviews/) · [Decisions](../../decisions.md)"]
    if like:
        items.append(f"Setup copied from `{like.name}`.")
    if design.get("evidence"):
        items.append(design["evidence"])
    if candidate["cases"]:
        rows = ["| Behavior | Determined by | Evidence | Resolution |", "| --- | --- | --- | --- |"]
        for case in candidate["cases"]:
            cells = [str(case[k] or "").replace("|", "\\|").replace("\n", " ")
                     for k in ("behavior", "determined_by", "evidence", "resolution")]
            rows.append("| " + " | ".join(cells) + " |")
        items.append("\n".join(rows))
    items.extend(["## Author notes", design.get("notes", "TODO: design choices and validity risks.")])
    return "\n\n".join(items) + "\n"


def scaffold(relai_dir: Path, key: str, candidate_id: str, task_id: str, like: Path | None,
             verifier: Path, quiet: bool = False, reuse: list[str] | None = None,
             inputs: dict | None = None, judges: Path | None = None,
             shared: tuple[History, Path] | None = None) -> tuple[int, str]:
    """Write one task; returns (exit code, report). Raises RuntimeError and leaves nothing behind when the task
    cannot be written."""
    if not TASK_ID_RE.match(task_id):
        raise RuntimeError(f"{task_id!r} is not a task id (lowercase letters, digits, dots, dashes, underscores)")
    final = relai_dir / "tests" / task_id
    if final.exists():
        raise RuntimeError(f"{final} already exists; scaffold.py writes only a new task")
    profile, problems = load_profile(relai_dir, key)
    if problems:
        raise RuntimeError("; ".join(problems))
    with record(relai_dir, key, write=False) as data:
        for entry in data["candidates"]:
            if entry["id"] == candidate_id:
                candidate = dict(entry)
                break
        else:
            raise RuntimeError(f"no candidate {candidate_id!r} in the record of {data['repo']}")
    design = candidate.get("design", {})
    if inputs is None:
        inputs = {}
    paths = {"protected", "restore", "new_files_ok", "git_fixtures"}
    if not isinstance(inputs, dict) or inputs.keys() - paths - {"hidden", "controls", "profile_checks", "suite_command"}:
        raise RuntimeError("inputs allow hidden, controls, profile_checks, suite_command, protected, restore, "
                           "new_files_ok and git_fixtures")
    checks = inputs.get("profile_checks", [])
    reserved = {"test", "fixes-the-bug", "tests-untouched", "no-regressions", "in-scope"}
    if (not isinstance(checks, list) or any(not isinstance(name, str) or not TASK_ID_RE.fullmatch(name)
                                           or name in reserved or name not in profile["commands"] for name in checks)
            or len(set(checks)) != len(checks)):
        raise RuntimeError("profile_checks needs distinct additional profile command ids")
    if checks and like:
        raise RuntimeError("--like already supplies the verifier and its checks")
    for name in paths & inputs.keys():
        if not isinstance(inputs[name], list) or not all(isinstance(g, str) and g for g in inputs[name]):
            raise RuntimeError(f"{name} needs a list of paths or globs")
    if not isinstance(inputs.get("controls", []), list):
        raise RuntimeError("controls must be a list")
    hidden = inputs.get("hidden")
    if "hidden" in inputs and (not isinstance(hidden, dict) or not hidden or
                               not all(isinstance(v, str) and v.strip() for v in hidden.values())):
        raise RuntimeError("hidden must map repository paths to test contents")
    tests = list(hidden) if hidden else [path for path in candidate["tests"] if path not in candidate["deleted_tests"]
             and is_test_path(path, profile["replay_globs"])]
    if not tests or not profile.get("replay"):
        raise RuntimeError("the profile needs a replay command, and the candidate a test file its replay_globs match")
    (relai_dir / "tests").mkdir(parents=True, exist_ok=True)
    task = Path(tempfile.mkdtemp(prefix=f".{task_id}-", dir=relai_dir / "tests"))
    try:
        git_dir = source_repo(relai_dir, key, fetch=False)
        patch = subprocess.run(["git", "diff", *PATCH_OPTIONS, candidate["start"], candidate["fix"], "--",
                                *candidate["sources"]], cwd=git_dir, capture_output=True)
        if patch.returncode != 0:
            raise RuntimeError(f"git diff failed: {patch.stderr.decode(errors='replace').strip()[-400:]}")
        (task / "solution").mkdir(parents=True, exist_ok=True)
        (task / "solution" / "fix.patch").write_bytes(patch.stdout)
        with tempfile.TemporaryDirectory(prefix="relai-scaffold-") as folder:
            scratch = Path(folder) / "start.git"
            bundle(git_dir, candidate["start"], task / "environment" / "repo.bundle", scratch, shared)
            blobs = new_blobs(git_dir, scratch, candidate)
            if like and reuse:
                copied = copy_controls(like, task, reuse, scratch, candidate["start"])
            else:
                copied = []
            added = add_controls(task, scratch, candidate["start"], inputs.get("controls", []))
        recipe = dockerfile(relai_dir, key, profile, candidate, blobs, shared[0].base if shared else None)
        write(task / "environment" / "Dockerfile", recipe)
        write(task / "solution" / "solve.sh", "#!/bin/bash\nset -euo pipefail\n"
              f"cd {shlex.quote(profile['workspace'])}\n"
              'git apply --whitespace=nowarn "$(dirname "$0")/fix.patch"\n', 0o755)
        for path in tests:
            target = task / "tests" / "hidden" / checked_path(path)
            if hidden:
                write(target, hidden[path])
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(subprocess.run(["git", "show", f"{candidate['fix']}:{path}"], cwd=git_dir,
                                              capture_output=True, check=True).stdout)
        for name in ("coding_checks.py", "test.sh"):
            shutil.copy2(verifier / name, task / "tests" / name)
        suite = (profile["commands"].get("test") or {})
        if like:
            params = {name: value for name, value in load_json(like / "tests" / "params.json").items()
                      if name not in PER_TASK_PARAMS}
            shutil.copy2(like / "tests" / "verify.py", task / "tests" / "verify.py")
            if (like / "tests" / "judges").is_dir():
                shutil.copytree(like / "tests" / "judges", task / "tests" / "judges")
            toml = (like / "task.toml").read_text(encoding="utf-8")
            if tomllib.loads(toml)["metadata"]["relai"]["coding"]["repo"] != key:
                raise RuntimeError("--like task belongs to another repository")
            first = (load_json(like / "controls" / "controls.json").get("first_command")
                     if (like / "controls" / "controls.json").is_file() else None)
        else:
            params = {"protected": list(profile["test_globs"]), "new_files_ok": list(profile["test_globs"])}
            calls = ['task.protected_untouched("tests-untouched")', 'task.hidden_tests("fixes-the-bug")']
            if suite:
                params["suite"] = {"command": suite["command"], "timeout_sec": suite["timeout_sec"]}
                calls.append('task.suite("no-regressions")')
            if "scope" in design:
                calls.append('task.in_scope("in-scope")')
            for name in checks:
                params[f"command_{name}"] = profile["commands"][name]
                calls.append(f'task.command("{name}", "command_{name}", "{name}")')
            write(task / "tests" / "verify.py", "from coding_checks import Task\n\ntask = Task()\n"
                  + "\n".join(calls) + "\ntask.write()\n")
            toml = minimal_task_toml(bool(suite), profile["user"], "scope" in design, checks)
            first = {"command": suite["command"], "timeout_sec": suite["timeout_sec"]} if suite else None
        if judges:
            toml = add_judges(task, toml, judges)
        if "suite_command" in inputs:
            command = inputs["suite_command"]
            if not params.get("suite") or not isinstance(command, str) or not command.strip():
                raise ValueError("suite_command needs an existing suite and a nonempty command")
            params["suite"]["command"] = command
        params.update({k: inputs[k] for k in paths & inputs.keys()})
        params.update({"workspace": profile["workspace"], "start_commit": candidate["start"], "hidden_tests": {
            "files": {f"hidden/{path}": path for path in tests},
            "command": profile["replay"].replace("{tests}", " ".join(shlex.quote(path) for path in tests)),
            "timeout_sec": profile["replay_timeout_sec"]}})
        if "scope" in design:
            params.setdefault("scope", {})["allowed"] = design["scope"]
        missing = [path for path in tests if not is_test_path(path, params.get("protected") or [])]
        params["protected"] = list(params.get("protected") or []) + missing
        write(task / "tests" / "params.json", json.dumps(params, indent=1) + "\n")
        protected = subprocess.run([sys.executable, str(task / "tests" / "coding_checks.py"), "protect", str(git_dir),
                                    candidate["start"], str(task)], capture_output=True, text=True)
        if params.get("git_fixtures") and protected.returncode:
            raise ValueError(protected.stderr.strip()[-300:])
        toml = set_keys(toml, {"task": {"name": f"relai/{task_id}"},
                               "metadata.relai": {"id": task_id, "behavior": design.get("behavior", "TODO"), "covers": []},
                               "metadata.relai.coding": {
                                   "repo": key, "workspace": profile["workspace"],
                                   "origin": candidate.get("ref") or candidate["id"], "start_commit": candidate["start"],
                                   "fix_commit": candidate["fix"], "fix_date": candidate["fix_date"][:10],
                                   "profile": profile_digest(relai_dir, key),
                                   **{k: design[k] for k in ("origin", "public", "request", "kind", "category")
                                      if k in design}}})
        if design:
            toml = set_criterion(toml, design.get("criterion", "TODO"))
        evaluators = declared_evaluators(tomllib.loads(toml))
        if len({ev["id"] for ev in evaluators}) != len(evaluators):
            raise ValueError("duplicate evaluator id in scaffold")
        for control in added:
            if control.get("expect") == "full":
                control["expect"] = {ev["id"]: ev.get("max_score", 1.0) for ev in evaluators if ev["type"] == "code"}
        write(task / "task.toml", toml)
        write(task / "controls" / "controls.json",
              json.dumps({**({"first_command": first} if first else {}), "controls": copied + added}, indent=1) + "\n")
        if added:
            _, problems = load_controls(task)
            if problems:
                raise ValueError("; ".join(problems))
        left = LEFT + (["task.toml: split, limits and evaluators are copied from the --like task; check each"]
                       if like else []) + ([f"tests/protected/: `coding_checks.py protect` failed: {protected.stderr.strip()[-300:]}"]
                       if protected.returncode != 0 else [])
        if design:
            left = ["task.toml: confirm the criteria, limits and split for this task", *left[2:]]
        if copied:
            left.append("Run copied controls on this task: " + ", ".join(c["id"] for c in copied))
        instruction = design.get("instruction", "TODO: the developer's request.")
        write(task / "instruction.md", instruction if instruction.endswith("\n") else instruction + "\n")
        write(task / "README.md", task_record(task_id, candidate, like))
        with _RENAME_LOCK:
            if final.exists():
                raise RuntimeError(f"{final} already exists; scaffold.py writes only a new task")
            task.rename(final)
        with record(relai_dir, key) as data:
            find(data, candidate_id)["task"] = task_id
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(str(exc)) from exc
    finally:
        shutil.rmtree(task, ignore_errors=True)
    summary = (f"wrote {final}" + (f", sharing files with {like.name}" if like else "")
               + "\nleft to write:\n" + "\n".join(f"  {item}" for item in left))
    if not quiet:
        print(summary)
    return (1 if protected.returncode != 0 else 0), summary


def read_inputs(files: list[Path]) -> dict:
    items = {}
    for path in files:
        data = load_json(path)
        if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
            fail(f"{path}: expected an object of task inputs by candidate id")
        overlap = data.keys() & items.keys()
        if overlap:
            fail(f"{path}: duplicate input ids {sorted(overlap)}")
        items.update(data)
    shared = items.pop("$shared", {})
    if shared.keys() & {"hidden", "start", "fix", "suite_command"}:
        fail("hidden tests, revisions and suite exceptions belong to individual tasks")
    defaults = shared.pop("design", {})
    if not isinstance(defaults, dict) or defaults.keys() - {"scope", "kind", "public", "request", "evidence"}:
        fail("shared design allows scope, kind, public, request and evidence")
    for cid, item in items.items():
        if not TASK_ID_RE.fullmatch(cid):
            fail(f"invalid candidate id {cid!r}")
        if not isinstance(shared.get("controls", []), list) or not isinstance(item.get("controls", []), list):
            fail("controls must be a list")
        if defaults:
            local = item.get("design", {})
            if not isinstance(local, dict):
                fail(f"{cid}: design must be an object")
            item["design"] = {**defaults, **local}
            if "evidence" in defaults and "evidence" in local:
                item["design"]["evidence"] = defaults["evidence"] + "\n\n" + local["evidence"]
        items[cid] = {**shared, **item, "controls": shared.get("controls", []) + item.get("controls", [])}
    return items


def prepare_batch(relai_dir: Path, key: str, inputs: dict, by: str, reason: str) -> None:
    """Record preselected designs in one transaction. Preserve prior decisions and refuse unresolved cases."""
    globs = test_globs(relai_dir, key)
    git_dir = source_repo(relai_dir, key, fetch=False)
    with record(relai_dir, key) as data:
        known = {c["id"]: c for c in data["candidates"]}
        for cid, item in inputs.items():
            candidate = known.get(cid)
            design = item.pop("design", None)
            if not isinstance(design, dict) or "criterion" not in design:
                fail(f"{cid}: batch needs a design with an explicit main criterion")
            if not candidate or "start" in item or "fix" in item:
                start, fix = item.pop("start", None), item.pop("fix", None)
                if not all(isinstance(v, str) and v.strip() for v in (start, fix)):
                    fail(f"{cid}: supply both start and fix for a new range")
                span = candidate_range(git_dir, fix + "^1" if start == "first-parent" else start, fix)
                if not candidate:
                    candidate = add_range(data, git_dir, globs, span, cid, None)
                elif (candidate["start"], candidate["fix"]) != span[:2]:
                    fail(f"{cid}: recorded range differs")
            if candidate.get("verdict") and candidate["verdict"]["decision"] != "keep":
                fail(f"{cid}: resolve the earlier verdict with screen.py first")
            set_design(candidate, design)
            previous = candidate.get("verdict")
            if not set_verdict(candidate, "keep", reason, by):
                fail(f"{cid}: unresolved case")
            if previous:
                candidate["verdict"] = previous


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("key", help="a key of [coding_evals].repos")
    parser.add_argument("candidate", nargs="*", help="one or more candidate ids in the screening record")
    parser.add_argument("--like", help="a validated task from the same repository to copy shared files from")
    parser.add_argument("--verifier", help="the folder holding coding_checks.py and test.sh, when --like is absent")
    parser.add_argument("--id", help="the new task's id, with one candidate (default: <key>--<candidate id>)")
    parser.add_argument("--shared-history", action="store_true", help="share one base bundle across the batch")
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS, help="candidates to scaffold at once (default 4)")
    parser.add_argument("--reuse-control", action="append", default=[], metavar="ID",
                        help="copy a named patch control from --like (repeatable)")
    parser.add_argument("--batch", type=Path, nargs="+", help="files of preselected designs and inputs")
    parser.add_argument("--selection", nargs=2, metavar=("WHO", "REASON"), help="who selected this batch and why")
    parser.add_argument("--inputs", type=Path, help="prepared tests, snapshot globs and controls by candidate id")
    parser.add_argument("--judges-from", type=Path, help="import judges and rubrics from this task TOML")
    parser.add_argument("--relai-dir")
    args = parser.parse_args()
    relai_dir = relai_root(args.relai_dir)
    if not REPO_KEY_RE.match(args.key):
        fail(f"{args.key!r} is not a repository key")
    if args.batch:
        if args.candidate or args.id or args.inputs or not args.selection or not all(v.strip() for v in args.selection):
            parser.error("--batch takes --selection WHO REASON instead of positional ids, --id or --inputs")
    elif args.selection or not args.candidate:
        parser.error("give candidate ids or --batch with --selection")
    if args.id and len(args.candidate) > 1:
        fail("--id names one task; give one candidate with it")
    like = Path(args.like).resolve() if args.like else None
    if args.judges_from and like:
        fail("--like already supplies judges")
    if args.reuse_control and not like:
        fail("--reuse-control requires --like")
    try:
        inputs = read_inputs(args.batch or [args.inputs]) if args.batch or args.inputs else {}
    except (ValueError, OSError, TypeError) as exc:
        fail(str(exc))
    if args.batch:
        args.candidate = list(inputs)
        if not args.candidate:
            fail("batch needs at least one candidate")
    if args.inputs and not all(cid in inputs for cid in args.candidate):
        fail("inputs must include an object for each requested candidate id")
    verifier = like / "tests" if like else Path(args.verifier).resolve() if args.verifier else None
    if verifier is None or not (verifier / "coding_checks.py").is_file() or not (verifier / "test.sh").is_file():
        fail("give --like <a task with tests/coding_checks.py and tests/test.sh> or --verifier <their folder>")
    if like and not (like / "task.toml").is_file():
        fail(f"{like} is not a task directory")
    if args.batch:
        try:
            prepare_batch(relai_dir, args.key, inputs, *args.selection)
        except (ValueError, OSError, RuntimeError) as exc:
            fail(str(exc))
    worst, refused = 0, []
    workers = min(len(args.candidate), max(1, args.jobs or 1))
    warn_contention("task assembly", workers)
    shared = None

    def build_one(candidate_id: str) -> tuple[str, int | None, str]:
        try:
            code, summary = scaffold(relai_dir, args.key, candidate_id, args.id or f"{args.key}--{candidate_id}",
                                     like, verifier, quiet=True, reuse=args.reuse_control,
                                     inputs=inputs.get(candidate_id), judges=args.judges_from, shared=shared)
            return candidate_id, code, summary
        except RuntimeError as exc:
            return candidate_id, None, f"error: {candidate_id}: {exc}; wrote nothing for {candidate_id}"
        except SystemExit as exc:
            return candidate_id, None, f"{exc}; wrote nothing for {candidate_id}"

    with tempfile.TemporaryDirectory(prefix="relai-batch-") as folder:
        if args.shared_history and len(args.candidate) > 1:
            with record(relai_dir, args.key, write=False) as data:
                starts = [find(data, cid)["start"] for cid in args.candidate]
            try:
                history = History(source_repo(relai_dir, args.key, fetch=False), starts)
                base = Path(folder) / "base.git"
                print(f"Shared base {history.base} for {len(starts)} tasks", flush=True)
                git("clone", "--bare", "--quiet", "-b", "main", str(history.bundle), str(base))
                shared = history, base
            except (OSError, RuntimeError) as exc:
                fail(f"cannot share history ({exc}), omit --shared-history for separate bundles")
        if workers <= 1:
            built = [build_one(candidate_id) for candidate_id in args.candidate]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                built = list(pool.map(build_one, args.candidate))
    for candidate_id, code, message in built:
        if code is None:
            refused.append(candidate_id)
            print(message, file=sys.stderr)
        else:
            worst = max(worst, code)
            print(message)
    return 2 if refused else worst


if __name__ == "__main__":
    sys.exit(main())
