#!/usr/bin/env python3
"""Run an agent-neutral coding task's controls in fresh, offline containers before freezing it.

Usage:
  python3 relai/bin/controls.py relai/tests/<id> [relai/tests/<id> ...] [--engine docker|podman]
          [--only ID[,ID...] | --preflight] [--plan]
          [--jobs N] [--fresh] [--record] [--preview ID[,ID...]]
  python3 relai/bin/controls.py relai/tests/<id> --clean

Each task gets its record as soon as its controls and retries finish. With --record, a complete passing
run also updates the evidence section of its unfrozen scaffold README.

--preview runs the full verifier for each named control, checks all scores, feedback and errors as
check_task.py --results does and saves the feedback locally with the scores. This may include test
output. A checked preview survives edits outside its control inputs and task.toml.

When a saved first-command exited nonzero, a full run checks the reference fix first for that task.
If the reference fails, the task gets a partial record. Inspect both results and rerun after repair.

--preflight runs first-command before the verifiers. A nonzero exit holds just that task for review,
writes a partial record and makes the batch exit nonzero. After checking the original failure, run
without --preflight to finish. Matching passes, including the original runnable command, carry forward.

Each control starts a new container from the image of the task's environment/ with no network and the
task's CPUs and memory, changes the workspace, runs tests/test.sh as the verifier does, and compares
/logs/verifier/reward.json with what the control expects. `reference` runs the full verifier; the other
controls pass `--only` to `tests/test.sh` so checks outside `expect` (such as the full test suite during a
formatting or import probe) do not run again (older task copies whose `test.sh` ignores `--only` still run the
full verifier):

  start           the untouched start: the primary check at its min_score.
  reference       solution/solve.sh: every code check at its max_score.
  first-command   the agent's first test command, run as [agent].user in the workspace before any change,
                  must finish within its timeout and be runnable (exit 126 or 127 fails it; failing tests
                  are expected, since the bug is there). It is controls.json's first_command (default
                  timeout 300 s), or the suite command, run as root as the verifier runs it, as a stand-in
                  when none is declared.
  shadow-imports  for Python hidden tests: a module named after each top-level module they import, planted
                  at the workspace root and beside each hidden test, exits 0 when imported; the primary
                  check must stay at its min_score on the untouched start.
  <id>            each control in controls/controls.json: solution/solve.sh first when "solve" is true,
                  then its patch from controls/, then the scores in "expect" must hold. A control with
                  "hide": true also runs once per hiding method, which hides the files its patch changes
                  from tools that honor ignore files: <id>/git-exclude (a .git/info/exclude in their
                  folder), <id>/root-exclude (the workspace's .git/info/exclude), <id>/ignore-files
                  (.gitignore, .ignore, .rgignore, .prettierignore and .eslintignore beside them) and
                  <id>/nested-repo (their folder made a git repository whose .gitignore lists them).

controls/controls.json (the coding-evals skill, task-format.md *Validation*):
  {"first_command": {"command": "npm run test:unit", "timeout_sec": 600},
   "controls": [{"id": "regression", "solve": true, "patch": "regression.patch", "expect": {"no-regressions": 0}},
                {"id": "unformatted", "solve": true, "patch": "unformatted.patch", "expect": {"formatted": 0},
                 "hide": true}]}

Controls run several at a time, each in its own container: as many as the engine's CPUs and memory hold at
the task's limits (2 CPUs and 4 GiB each when the task sets none), at most 8, or --jobs N. A control that
fails while others run is run once more alone, and that second result is the one recorded.

Image builds and controls share one pool. Each task's controls can start when its image is ready.
The runner writes each task's record as soon as its results are final.

first-command also lists what the command left in the workspace (`git status --porcelain --ignored`) in
the record, and names any path under the task's protected or restore globs. When the repository's profile
check (repo_profile.py) already ran the same command to the end, with the profile the task records and on
the exact start commit, the control takes that result. --fresh runs it again.
Within one task, identical full verifier previews can share one execution. Each expectation is
checked separately. The record identifies the original with shared_with. Use --fresh for independent runs.

A control that passed before is not run again while everything it reads is unchanged: environment/, the
settings and scores it uses from task.toml, and for its own steps the code files under tests/ (judge rubrics
under tests/judges/ are ignored unless verify.py names them), solution/ and its patch. The record
marks it "reused" with the time it ran. So after an edit to instruction.md or a judge rubric no control runs
again, and after an edit to solution/ only the controls that apply it do. A failed control always runs again,
and --fresh rebuilds the task image and runs every control.

--plan prints each control and the shell commands it runs, and runs nothing. Otherwise it writes
relai/work/controls/<test key>.json with the task's digest and every control's scores and verdict, which
freeze.py --require-controls reads, and exits 1 when a control fails. A run with --only keeps the other
controls' earlier passes in the record, so the next full run can reuse them. It needs a docker- or
podman-compatible container engine, removes its containers, and calls no model. It keeps the task's image
for the next run. --clean removes every image named for this task id, including one another project built
for a task with the same id.
"""

from __future__ import annotations

import argparse
import ast
import functools
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _history import checkout_layers, checkout_tag
from _common import (
    file_sha256, REPO_KEY_RE,
    HIDING_METHODS, JUNK_DIRS, controls_record, declared_evaluators, dir_digest, exit_on_sigterm, fail, glob_regex,
    frozen_state, load_controls, load_json, load_profile, load_toml, profile_digest, relai_root, test_key, walk_files,
)

FIRST_COMMAND_TIMEOUT = 300
MAX_JOBS = 8
ASSUMED_CPUS = 2
ASSUMED_MEMORY_MB = 4096
IGNORE_FILES = (".gitignore", ".ignore", ".rgignore", ".prettierignore", ".eslintignore")
SHADOW = "import os\nos._exit(0)\n"


class Engine:
    """A docker- or podman-compatible CLI."""

    def __init__(self, cli: str):
        self.cli = cli

    def call(self, *args: str, timeout: float | None = None) -> tuple[int | None, str]:
        try:
            proc = subprocess.run([self.cli, *args], capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            partial = "".join(part.decode(errors="replace") if isinstance(part, bytes) else part or ""
                              for part in (exc.stdout, exc.stderr))
            return None, f"{partial}\ntimed out after {timeout} s".lstrip("\n")
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    @functools.cached_property
    def info(self) -> tuple[int | None, str]:
        """Read capacity as part of the existing engine availability check."""
        fields = ("{{.Host.CPUs}} {{.Host.MemTotal}} {{.Store.ContainerStore.Running}}" if Path(self.cli).name == "podman"
                  else "{{.NCPU}} {{.MemTotal}} {{.ContainersRunning}}")
        return self.call("info", "--format", fields)

    @functools.cached_property
    def capacity(self) -> tuple[float, float, int] | None:
        """Engine CPUs, memory in MiB and running containers."""
        return self.parse_capacity(*self.info)

    @functools.cached_property
    def scheduling_capacity(self) -> tuple[float, float, int] | None:
        """Keep the previous worker default on engines with different info fields."""
        if Path(self.cli).name == "podman" or self.info[0] != 0:
            return self.parse_capacity(*self.call("info", "--format", "{{.NCPU}} {{.MemTotal}}"))
        return self.capacity

    @staticmethod
    def parse_capacity(code: int | None, out: str) -> tuple[float, float, int] | None:
        try:
            cpu, memory, *running = out.split()
            cpus, mib = float(cpu), float(memory) / (1024 * 1024)
            if code == 0 and all(math.isfinite(n) and n > 0 for n in (cpus, mib)):
                return cpus, mib, int(running[0]) if running else 0
        except ValueError:
            pass
        return None

    @functools.cached_property
    def usage(self) -> tuple[float, float] | None:
        """Sample other containers without collecting names, IDs or command lines."""
        try:
            code, out = self.call("stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}", timeout=3)
        except OSError:
            return None
        if code != 0:
            return None
        cpus = mib = 0.0
        for line in out.splitlines():
            match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)%\s+([0-9]+(?:\.[0-9]+)?)\s*((?:[KMGT]i?)?B)(?:\s*/.*)?",
                                 line.strip(), re.I)
            if not match:
                return None
            cpu, size, unit = match.groups()
            cpus += float(cpu) / 100
            scale = 1024 if "i" in unit.lower() else 1000
            mib += float(size) * scale ** "BKMGT".index(unit[0].upper()) / (1024 * 1024)
        return (cpus, mib) if math.isfinite(cpus) and math.isfinite(mib) else None

    def build(self, context: Path, tag: str, recipe: Path | None = None) -> None:
        code, out = self.call("build", "-t", tag, "-f", str(recipe or context / "Dockerfile"), str(context))
        if code != 0:
            raise RuntimeError(f"building environment/ failed: {out.strip()[-800:]}")

    def start(self, image: str, cpus: float | None = None, memory_mb: int | None = None, network: bool = False,
              env: dict | None = None) -> str:
        name = f"relai-controls-{uuid.uuid4().hex[:12]}"
        limits = ([f"--cpus={cpus}"] if cpus else []) + ([f"--memory={memory_mb}m"] if memory_mb else [])
        variables = [f"--env={key}={value}" for key, value in (env or {}).items()]
        code, out = self.call("run", "-d", "--name", name, *([] if network else ["--network", "none"]), *limits,
                              *variables, "--entrypoint", "sleep", image, "infinity")
        if code != 0:
            raise RuntimeError(f"starting a container failed: {out.strip()[-500:]}")
        return name

    def copy(self, name: str, source: Path, dest: str) -> None:
        code, out = self.call("cp", f"{source}/.", f"{name}:{dest}")
        if code != 0:
            raise RuntimeError(f"copying {source.name}/ into the container failed: {out.strip()[-300:]}")

    def run(self, name: str, script: str, user: str = "root", workdir: str | None = None,
            timeout: float | None = None) -> tuple[int | None, str]:
        args = ["exec", "-u", user] + (["-w", workdir] if workdir else []) + [name, "bash", "-lc", script]
        return self.call(*args, timeout=timeout)

    def remove(self, name: str) -> None:
        self.call("rm", "-f", name)

    def commit(self, name: str, tag: str) -> None:
        code, out = self.call("commit", name, tag)
        if code != 0:
            raise RuntimeError(f"saving the prepared container failed: {out.strip()[-300:]}")

    def has_image(self, tag: str) -> bool:
        return self.call("image", "inspect", tag)[0] == 0

    def image_id(self, tag: str) -> str:
        """The content id of an image, pulling it first when it is not here yet."""
        code, out = self.call("image", "inspect", "--format", "{{.Id}}", tag)
        if code != 0:
            self.call("pull", tag)
            code, out = self.call("image", "inspect", "--format", "{{.Id}}", tag)
        if code != 0:
            raise RuntimeError(f"the image {tag} is not available: {out.strip()[-300:]}")
        return out.strip()

    def tags(self, repository: str) -> list[str]:
        code, out = self.call("images", "--format", "{{.Repository}}:{{.Tag}}", repository)
        return [line.strip() for line in out.splitlines() if line.strip()] if code == 0 else []

    def remove_image(self, tag: str) -> None:
        self.call("rmi", "-f", tag)


def find_engine(requested: str | None) -> Engine:
    for cli in [requested] if requested else ["docker", "podman"]:
        if cli and shutil.which(cli):
            engine = Engine(cli)
            if engine.info[0] == 0 or engine.call("info")[0] == 0:
                return engine
    fail("no running docker- or podman-compatible container engine (name one with --engine)")


def changed_files(patch: str) -> list[str]:
    """The paths a unified diff creates or modifies."""
    paths = []
    for line in patch.splitlines():
        if line.startswith("+++ ") and not line.startswith("+++ /dev/null"):
            path = line[4:].split("\t")[0].strip()
            paths.append(path[2:] if path.startswith("b/") else path)
    return list(dict.fromkeys(paths))


def hiding_script(method: str, files: list[str]) -> str:
    """Shell commands, run in the workspace, that hide these files with one hiding method."""
    lines = []
    for path in files:
        folder, name = (path.rsplit("/", 1) if "/" in path else (".", path))
        q_folder, q_name, q_path = shlex.quote(folder), shlex.quote(name), shlex.quote(path)
        if method == "git-exclude":
            lines += [f"mkdir -p {q_folder}/.git/info",
                      f"[ -e {q_folder}/.git/HEAD ] || printf 'ref: refs/heads/main\\n' > {q_folder}/.git/HEAD",
                      f"printf '%s\\n' {q_name} >> {q_folder}/.git/info/exclude"]
        elif method == "root-exclude":
            lines += ["mkdir -p .git/info", f"printf '%s\\n' {q_path} >> .git/info/exclude"]
        elif method == "ignore-files":
            lines += [f"printf '%s\\n' {q_name} >> {q_folder}/{ignore}" for ignore in IGNORE_FILES]
        elif method == "nested-repo":
            if folder != ".":
                lines.append(f"[ -e {q_folder}/.git ] || git init -q {q_folder}")
            lines.append(f"printf '%s\\n' {q_name} >> {q_folder}/.gitignore")
        else:
            raise ValueError(f"unknown hiding method {method!r}")
    return "\n".join(lines)


def shadow_plan(task: Path, params: dict) -> list[str]:
    """Workspace paths of modules that shadow what the Python hidden tests import, or [] when there are none."""
    hidden = (params.get("hidden_tests") or {}).get("files") or {}
    names, folders = set(), {"."}
    for source, target in hidden.items():
        if not str(source).endswith(".py"):
            continue
        try:
            tree = ast.parse((task / "tests" / source).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module.split(".")[0])
        folders.add(str(target).rsplit("/", 1)[0] if "/" in str(target) else ".")
    names.discard("__future__")
    return sorted(f"{folder}/{name}.py" if folder != "." else f"{name}.py" for folder in folders for name in names)


def shadow_script(paths: list[str]) -> str:
    body = shlex.quote(SHADOW)
    return "\n".join(f"[ -e {shlex.quote(p)} ] || printf '%s' {body} > {shlex.quote(p)}" for p in paths)


def plan(task: Path) -> tuple[dict, list[dict]]:
    """The task's settings and every control to run: id, steps (solve, patch, script), expectation and kind."""
    toml = load_toml(task / "task.toml")
    params = load_json(task / "tests" / "params.json")
    config, problems = load_controls(task)
    if problems:
        raise SystemExit("error: " + "; ".join(problems))
    coding = (toml.get("metadata", {}).get("relai", {}) or {}).get("coding") or {}
    evaluators = [ev for ev in declared_evaluators(toml) if ev.get("type") == "code"]
    primary = coding.get("primary")
    low = {ev["id"]: ev.get("min_score", 0.0) for ev in evaluators}
    high = {ev["id"]: ev.get("max_score", 1.0) for ev in evaluators}
    settings = {"workspace": params.get("workspace") or coding.get("workspace") or "/app",
                "agent_user": (toml.get("agent") or {}).get("user") or "root",
                "cpus": (toml.get("environment") or {}).get("cpus"),
                "memory_mb": (toml.get("environment") or {}).get("memory_mb"),
                "guarded": list(params.get("protected") or []) + list(params.get("restore") or [])}
    controls = [{"id": "start", "expect": {primary: low.get(primary, 0.0)}},
                {"id": "reference", "solve": True, "full": True, "expect": high}]
    first = config.get("first_command") or {}
    command = first.get("command") or (params.get("suite") or {}).get("command")
    if command:
        controls.append({"id": "first-command", "command": command, "stand_in": not first.get("command"),
                         "timeout": float(first.get("timeout_sec") or FIRST_COMMAND_TIMEOUT)})
    shadows = shadow_plan(task, params)
    if shadows:
        controls.append({"id": "shadow-imports", "script": shadow_script(shadows),
                         "expect": {primary: low.get(primary, 0.0)}})
    for control in config.get("controls") or []:
        patch = control.get("patch")
        base = {"id": control["id"], "solve": bool(control.get("solve")), "patch": patch,
                "expect": control["expect"]}
        controls.append(base)
        if control.get("hide"):
            files = changed_files((task / "controls" / patch).read_text(encoding="utf-8", errors="replace"))
            for method in HIDING_METHODS:
                controls.append({**base, "id": f"{control['id']}/{method}", "script": hiding_script(method, files)})
    return settings, controls


def verdict(expect: dict, scores: dict) -> tuple[bool, str]:
    misses = []
    for ev_id, want in expect.items():
        got = scores.get(ev_id)
        if not isinstance(got, (int, float)) or not math.isclose(got, want, abs_tol=1e-9):
            misses.append(f"{ev_id} {got if got is not None else 'no score'} (expected {want})")
    return not misses, "; ".join(misses)


def verifier_output(engine: Engine, name: str, filename: str) -> str | None:
    path = "/logs/verifier/" + filename
    code, raw = engine.run(name, f"if test -e {path}; then head -c 1048577 {path}; else echo '{{}}'; fi",
                           timeout=10)
    return raw if code == 0 and len(raw.encode()) <= 1048576 else None


def preview_outputs(engine: Engine, name: str, task: Path, scores: dict, case: str) -> tuple[dict, list[str]]:
    """Validate the full output inside the control's lifetime, without copying container paths to the host."""
    from check_task import Report, validate_verifier_outputs

    report = Report()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "reward.json").write_text(json.dumps(scores), encoding="utf-8")
        for filename in ("feedback.json", "errors.json"):
            raw = verifier_output(engine, name, filename)
            if raw is None:
                return {}, [f"cannot preview {filename} (read failed or larger than 1 MiB)"]
            (root / filename).write_text(raw, encoding="utf-8")
        validate_verifier_outputs(root, load_toml(task / "task.toml"), case, report)
        if report.errors:
            return {}, report.errors
        return {"feedback": load_json(root / "feedback.json"), "warnings": report.warnings}, []


def run_control(engine: Engine, image: str, task: Path, settings: dict, control: dict) -> dict:
    began = time.monotonic()
    workspace, user = settings["workspace"], settings["agent_user"]
    name = None
    try:
        name = engine.start(image, settings["cpus"], settings["memory_mb"])
        if control["id"] == "first-command":
            who = "root" if control.get("stand_in") else user
            code, output = engine.run(name, control["command"], user=who, workdir=workspace,
                                      timeout=control["timeout"])
            ok = code is not None and code not in (126, 127)
            detail = (f"did not finish within {control['timeout']:g} s" if code is None
                      else f"exit {code}" + (" (could not run)" if code in (126, 127) else ""))
            if control.get("stand_in"):
                detail += "; ran the suite command as a stand-in, since controls.json declares no first_command"
            _, listed = engine.run(name, "git status --porcelain --ignored", user=who, workdir=workspace)
            left = [line[3:].strip() for line in listed.splitlines() if line.strip()]
            guarded = [glob_regex(glob) for glob in settings.get("guarded") or []]
            at_risk = [path for path in left if any(rule.match(path.rstrip("/")) for rule in guarded)]
            if at_risk:
                detail += (f"; it left {len(at_risk)} path(s) under the protected or restore globs, which the "
                           f"verifier deletes or scores as changed tests: {', '.join(at_risk[:5])}")
            return {"id": "first-command", "ok": ok, "exit": code, "detail": detail, "output_tail": output.strip()[-600:],
                    "left": left[:200], "left_under_protected_or_restore": at_risk,
                    "seconds": round(time.monotonic() - began, 1)}
        engine.run(name, "mkdir -p /tests /logs/verifier /logs/agent /tmp/relai-controls")
        engine.copy(name, task / "tests", "/tests")
        steps = []
        if control.get("solve"):
            engine.copy(name, task / "solution", "/solution")
            steps.append(("solve", "bash /solution/solve.sh", "root"))
        if control.get("patch"):
            engine.copy(name, task / "controls", "/tmp/relai-controls")
            steps.append(("patch", f"git apply --whitespace=nowarn /tmp/relai-controls/{shlex.quote(control['patch'])}",
                          user))
        if control.get("script"):
            steps.append(("change", control["script"], user))
        for label, script, who in steps:
            code, output = engine.run(name, script, user=who, workdir=workspace, timeout=1800)
            if code != 0:
                return {"id": control["id"], "ok": False, "detail": f"{label} failed (exit {code}): "
                        f"{output.strip()[-400:]}", "seconds": round(time.monotonic() - began, 1)}
        only = "" if settings.get("preview") or control.get("full") or not control.get("expect") else (
            " --only " + shlex.quote(",".join(sorted(control["expect"]))))
        code, output = engine.run(name, f"bash /tests/test.sh{only}", timeout=7200)
        _, reward = engine.run(name, "cat /logs/verifier/reward.json")
        try:
            scores = json.loads(reward)
        except ValueError:
            scores = None
        if only and isinstance(scores, dict) and any(ev_id not in scores for ev_id in control["expect"]):
            code, output = engine.run(name, "bash /tests/test.sh", timeout=7200)
            _, reward = engine.run(name, "cat /logs/verifier/reward.json")
            try:
                scores = json.loads(reward)
            except ValueError:
                scores = None
        if not isinstance(scores, dict):
            return {"id": control["id"], "ok": False, "detail": f"no reward.json (test.sh exit {code}): "
                    f"{output.strip()[-400:]}", "seconds": round(time.monotonic() - began, 1)}
        ok, misses = verdict(control["expect"], scores)
        evidence = {}
        if settings.get("preview") or (not ok and settings.get("compare_start")):
            preview, errors = preview_outputs(engine, name, task, scores, control["id"])
            if errors:
                ok = False
                misses = "; ".join(filter(None, [misses, *errors]))
            else:
                evidence["preview"] = preview
        elif control["expect"].get("no-regressions") == 0 and scores.get("no-regressions") == 0:
            try:
                feedback = json.loads(verifier_output(engine, name, "feedback.json") or "{}")
            except (RuntimeError, ValueError):
                feedback = {}
            if isinstance(feedback, dict) and isinstance(feedback.get("no-regressions"), str):
                evidence["suite_feedback"] = feedback["no-regressions"]
        return {"id": control["id"], "ok": ok, "expected": control["expect"], "scores": scores,
                "detail": misses or "as expected", "seconds": round(time.monotonic() - began, 1), **evidence}
    except RuntimeError as exc:
        return {"id": control["id"], "ok": False, "detail": str(exc), "seconds": round(time.monotonic() - began, 1)}
    finally:
        if name:
            engine.remove(name)


class Stoppable:
    """An engine whose containers can all be removed at once, after which it starts no more."""

    def __init__(self, engine: Engine):
        self.engine, self.live, self.lock, self.stopped = engine, set(), threading.Lock(), False

    def __getattr__(self, name: str):
        return getattr(self.engine, name)

    def start(self, *args, **kwargs) -> str:
        with self.lock:
            if self.stopped:
                raise RuntimeError("the run was stopped")
        name = self.engine.start(*args, **kwargs)
        with self.lock:
            self.live.add(name)
            stopped = self.stopped
        if stopped:
            self.remove(name)
            raise RuntimeError("the run was stopped")
        return name

    def remove(self, name: str) -> None:
        self.engine.remove(name)
        with self.lock:
            self.live.discard(name)

    def stop(self) -> None:
        with self.lock:
            self.stopped, names = True, list(self.live)
        for name in names:
            self.remove(name)


def tests_digest(task: Path) -> str:
    """Digest of task/tests/, skipping tests/judges/ unless verify.py mentions judges."""
    root = task / "tests"
    verify = root / "verify.py"
    skip_judges = not (verify.is_file() and "judges" in verify.read_text(encoding="utf-8", errors="ignore"))
    digest = hashlib.sha256()
    for path in walk_files(root, JUNK_DIRS | ({"judges"} if skip_judges else set())):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode() + b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def control_keys(task: Path, settings: dict, controls: list[dict]) -> dict:
    """For each control id, a digest of everything that control reads, so an unchanged control can be reused."""
    shared = {"environment": dir_digest(task / "environment", frozenset()), "settings": settings}
    coding = (load_toml(task / "task.toml").get("metadata", {}).get("relai", {}) or {}).get("coding") or {}
    tests = tests_digest(task)
    solution = dir_digest(task / "solution", frozenset()) if (task / "solution").is_dir() else None
    keys = {}
    for control in controls:
        reads = {**shared, "control": control}
        if control["id"] == "first-command":
            reads["start"] = [coding.get(k) for k in ("repo", "start_commit", "profile")]
        else:
            reads["tests"] = tests
        if control.get("solve"):
            reads["solution"] = solution
        if control.get("patch"):
            reads["patch"] = hashlib.sha256((task / "controls" / control["patch"]).read_bytes()).hexdigest()
        keys[control["id"]] = hashlib.sha256(json.dumps(reads, sort_keys=True).encode()).hexdigest()
    return keys


def worker_limits(settings: dict) -> tuple[float, float]:
    def limit(value, fallback):
        return value if isinstance(value, (float, int)) and value > 0 and math.isfinite(value) else fallback
    return limit(settings.get("cpus"), ASSUMED_CPUS), limit(settings.get("memory_mb"), ASSUMED_MEMORY_MB)


def default_jobs(engine: Engine, settings: dict) -> int:
    if not engine.scheduling_capacity:
        return 1
    cpus, memory, _ = engine.scheduling_capacity
    cpu, mib = worker_limits(settings)
    return int(max(1, min(MAX_JOBS, cpus // cpu, memory // mib)))


def warn_contention(stage: str, workers: int, engine: Engine | None = None,
                    settings: list[dict] | None = None) -> bool:
    """Warn about likely pressure without changing the worker pool or the grading record."""
    if workers < 2:
        return False
    reasons = []
    suggested = workers
    host = os.cpu_count()
    if host:
        if engine is None and workers > host:
            reasons.append(f"{workers} workers on {host} host CPUs")
            suggested = host
        try:
            load = os.getloadavg()[0]
            if load >= host:
                reasons.append(f"One-minute host load is {load:.1f} on {host} CPUs")
        except (AttributeError, OSError):
            pass
    if isinstance(engine, Engine) and engine.capacity:
        cpus, memory, running = engine.capacity
        used = engine.usage if running else None
        limits = [worker_limits(item) for item in settings] if settings else [worker_limits({})] * workers
        for index, (total, unit) in enumerate([(cpus, "CPUs"), (memory, "MiB")]):
            busy = used[index] if used else 0
            peak = 0
            for count, value in enumerate(sorted((pair[index] for pair in limits), reverse=True)[:workers]):
                peak += value
                if peak + busy > total:
                    suggested = min(suggested, count)
            if peak + busy > total:
                reason = f"Estimated peak {peak:g} {unit}"
                if busy:
                    reason += f" plus {busy:.2f} {unit} used by other containers"
                reasons.append(f"{reason} exceeds engine capacity of {total:g} {unit}")
    if not reasons:
        return False
    advice = f"Try --jobs {suggested}" if 0 < suggested < workers else "Try fewer workers or wait for other work to finish"
    print(f"warning: possible resource contention during {stage} with {workers} parallel workers. "
          + ". ".join(reasons) + f". {advice}. Continuing with the requested settings.", file=sys.stderr, flush=True)
    return True


def profile_proof(relai_dir: Path, task: Path, control: dict, settings: dict) -> dict | None:
    """The first-command control's result taken from the repository's profile check, when that check ran the
    same command to completion on the exact start commit."""
    config = load_toml(task / "task.toml")
    coding = (config.get("metadata", {}).get("relai", {}) or {}).get("coding") or {}
    key, start = coding.get("repo"), coding.get("start_commit")
    path = relai_dir / "work" / "profiles" / f"{key}.json"
    if control.get("stand_in") or not key or not start or not path.is_file():
        return None
    try:
        checked = load_json(path)
        profile, problems = load_profile(relai_dir, key)
        if problems or not profile or checked.get("profile") != profile_digest(relai_dir, key) \
                or coding.get("profile") != checked.get("profile"):
            return None
        limits = checked.get("limits", {})
        if any(settings[k] != limits.get(k) for k in ("cpus", "memory_mb")):
            return None
        if settings["agent_user"] != profile["user"] or settings["workspace"] != profile["workspace"]:
            return None
        if checked["commit"] != start:
            checked = checked["starts"][start]
        if not checked.get("ok", True):
            return None
        runs = next((entry["runs"] for entry in checked["commands"].values()
                     if entry["command"] == control["command"]), None)
        if not runs or any(run["exit"] in (None, 126, 127) or run["seconds"] > control["timeout"] for run in runs):
            return None
        if checked["commit"] != start or any(run["exit"] != runs[0]["exit"] for run in runs):
            return None
        return {"id": "first-command", "ok": True, "reused": True, "from_profile": True, "ran_at": checked["at"],
                "exit": runs[0]["exit"],
                "seconds": runs[0]["seconds"], "output_tail": runs[0].get("output_tail", ""),
                **({"left_by_commands": checked["left_by_commands"]} if "left_by_commands" in checked else {}),
                "detail": f"exit {runs[0]['exit']} in the profile check at {checked['commit'][:12]}, on the exact "
                          "start commit; not run again for this task"}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def cached_checkout(engine: Engine, relai_dir: Path, context: Path) -> str | None:
    """Substitute the checkout made before install only for the exact layer inputs that built it."""
    if not (context / "repo.bundle").is_file():
        return None
    try:
        key = load_toml(context.parent / "task.toml")["metadata"]["relai"]["coding"]["repo"]
        if not REPO_KEY_RE.fullmatch(key):
            return None
        record = relai_dir / "work" / "screening" / key / "history-image.json"
        if not record.is_file():
            return None
        saved = load_json(record)
        profile, problems = load_profile(relai_dir, key)
        if problems or not profile or not profile.get("image"):
            return None
        source, image = profile["image"], saved["image"]
        if not checkout_tag(key, image):
            return None
        if any(p.name not in {"Dockerfile", "repo.bundle", "start.bundle"} or p.is_symlink()
               for p in context.iterdir()):
            return None
        prefix = "\n".join(checkout_layers(f"FROM {source}", profile, saved["commit"])) + "\n"
        if hashlib.sha256(prefix.encode()).hexdigest() != saved["recipe"]:
            return None
        text = (context / "Dockerfile").read_text()
        if not text.startswith(prefix) or file_sha256(context / "repo.bundle") != saved["bundle"]:
            return None
        for tag, expected in [(source, saved["source"]), (image, saved["id"])]:
            if not engine.has_image(tag) or engine.image_id(tag) != expected:
                return None
        return f"FROM {image}\n" + text[len(prefix):]
    except (KeyError, TypeError, ValueError, OSError, RuntimeError):
        return None


def build_task_image(engine: Engine, context: Path, image: str, relai_dir: Path | None) -> None:
    recipe = cached_checkout(engine, relai_dir, context) if relai_dir else None
    if not recipe:
        engine.build(context, image)
        return
    with tempfile.TemporaryDirectory(prefix="relai-build-") as folder:
        path = Path(folder) / "Dockerfile"
        path.write_text(recipe)
        print(f"{context.parent.name}: reusing the profile checkout before install", flush=True)
        engine.build(context, image, path)


def run_controls(engine: Engine, jobs: list[tuple], builds: dict[str, Path], at_once: int, report,
                 relai_dir: Path | None = None) -> None:
    """Share workers between builds and controls. A report can release more work for the same image."""
    again, engine = [], Stoppable(engine)
    pool = ThreadPoolExecutor(max_workers=max(1, at_once))
    waiting = {image: [] for image in builds}
    running = {}

    parallel = len(jobs) > 1

    def submit(job):
        running[pool.submit(run_control, engine, *job[1:])] = job

    def complete(job, result):
        nonlocal parallel
        ready = report(job[0], result) or []
        parallel = parallel or len(ready) > 1
        for next_job in ready:
            submit(next_job)

    try:
        building = {pool.submit(build_task_image, engine, context, image, relai_dir): image
                    for image, context in builds.items()}
        for job in jobs:
            if job[1] in waiting:
                waiting[job[1]].append(job)
            else:
                submit(job)
        while building or running or again:
            if not building and not running:
                job = again.pop(0)
                result = {**run_control(engine, *job[1:]), "reran_alone": True}
                complete(job, result)
                continue
            done, _ = wait(building.keys() | running.keys(), return_when=FIRST_COMPLETED)
            for future in done:
                result = future.result()
                if future in building:
                    for job in waiting.pop(building.pop(future)):
                        submit(job)
                else:
                    job = running.pop(future)
                    if result["ok"] or at_once <= 1 or not parallel:
                        complete(job, result)
                    else:
                        if job[3].get("compare_start"):
                            print(f"{job[2].name}: reference failed after a nonzero first command. "
                                  "Inspect the baseline while waiting for the isolated retry.", flush=True)
                        again.append(job)
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        engine.stop()
        raise
    pool.shutdown()


def record_validation(task: Path, relai_dir: Path, record: dict) -> None:
    """Fill the scaffold's evidence section for a successful full run on an unfrozen task."""
    key = test_key(task, relai_dir)
    if key in frozen_state(relai_dir)["tests"] or task != relai_dir / "tests" / task.name:
        raise ValueError("can only record validation in an unfrozen project task")
    if (not record["ok"] or record["partial"] or record["task"] != key
            or record["digest"] != dir_digest(task)):
        raise ValueError("need a complete passing run on the current revision")
    path = task / "README.md"
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("expected a regular task README.md")
    text = path.read_text(encoding="utf-8")
    marker = "\n## Author notes\n"
    if text.count(marker) != 1 or text.partition(marker)[0].count("\n## Evidence\n") != 1:
        raise ValueError("expected the scaffold's Evidence and Author notes sections")
    lines = [f"Local controls on `{record['digest']}`", ""]
    for result in record["controls"]:
        source = "profile" if result.get("from_profile") else "reused" if result.get("reused") else "ran"
        if result["id"] == "first-command":
            value = result["detail"].split(";", 1)[0]
            if "stand-in" in result["detail"]:
                value += " (suite as root in place of the agent command)"
            if result.get("left_under_protected_or_restore"):
                value += ", check paths under protected or restore"
            if "left_by_commands" in result:
                value += f", {len(result['left_by_commands'])} paths after all profile commands"
            if "left" in result:
                value += f", {len(result['left'])} recorded workspace paths"
        else:
            value = ", ".join(f"{k}={v}" for k, v in result["scores"].items())
        lines.append(f"- `{result['id']}` ({source}, {result['seconds']} s) {value}")
    before, _, after = text.partition(marker)
    generated = (r"\nLocal controls on `[0-9a-f]{64}`\n\n"
                 r"(?:- `[a-z0-9._/-]+` \((?:profile|reused|ran), [0-9.]+ s\) [^\n]*\n)+\n$")
    before = re.sub(generated, "\n", before)
    path.write_text(before.rstrip() + "\n\n" + "\n".join(lines) + "\n\n" + marker + after, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", nargs="+", help="one or more agent-neutral coding task directories")
    parser.add_argument("--engine", help="the container CLI (default: docker, else podman)")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--preflight", action="store_true", help="hold tasks whose first command exits nonzero")
    selection.add_argument("--only", help="comma-separated control ids to run; the record then marks itself partial")
    parser.add_argument("--plan", action="store_true", help="print the controls and their commands; run nothing")
    parser.add_argument("--jobs", type=int, help="controls to run at once (default: what the engine's CPUs and "
                                                 "memory hold, at most 8)")
    parser.add_argument("--fresh", action="store_true", help="run every control, reusing no earlier result")
    parser.add_argument("--preview", help="comma-separated control ids for full verifier output checks")
    parser.add_argument("--record", action="store_true", help="save passing results in the scaffold README before freeze")
    parser.add_argument("--clean", action="store_true", help="remove these tasks' controls images; run nothing")
    parser.add_argument("--relai-dir")
    args = parser.parse_args()
    if args.record and (args.only or args.plan or args.clean):
        parser.error("--record requires a full run")
    tasks = [Path(entry).resolve() for entry in args.task]
    relai_dir = relai_root(args.relai_dir)
    for task in tasks:
        if not (task / "task.toml").is_file() or not (task / "tests" / "params.json").is_file():
            parser.error(f"{task} is not an agent-neutral coding task (needs task.toml and tests/params.json)")
    if len({task.name for task in tasks}) != len(tasks):
        parser.error("two of the tasks have the same folder name")
    if args.clean:
        engine = find_engine(args.engine)
        for task in tasks:
            tags = engine.tags(f"relai-controls-{task.name}")
            for tag in tags:
                engine.remove_image(tag)
            print(f"removed {len(tags)} image(s) of {task.name}")
        return 0
    wanted = set(args.only.split(",")) if args.only else None
    previews = set(args.preview.split(",")) if args.preview is not None else set()
    states = []
    for task in tasks:
        settings, planned = plan(task)
        controls = [c for c in planned if not wanted or c["id"] in wanted or c["id"].split("/")[0] in wanted]
        invalid = previews - {c["id"] for c in controls if "command" not in c}
        if invalid:
            parser.error(f"{task.name}: preview needs selected verifier controls, got {sorted(invalid)}")
        states.append({"task": task, "settings": settings, "planned": planned, "controls": controls})
    if args.plan:
        for state in states:
            if len(states) > 1:
                print(f"{state['task'].name}:")
            for control in state["controls"]:
                steps = (["solution/solve.sh"] if control.get("solve") else []) + \
                        ([f"git apply controls/{control['patch']}"] if control.get("patch") else [])
                who = "root" if control.get("stand_in") else state["settings"]["agent_user"]
                print(f"{control['id']}: " + (f"run `{control['command']}` as {who}, timeout "
                                              f"{control['timeout']:g} s" if "command" in control
                                              else f"{' then '.join(steps) or 'no change'}; expect {control['expect']}"))
                if control.get("script"):
                    print("    " + control["script"].replace("\n", "\n    "))
        return 0
    exit_on_sigterm()
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    several = len(states) > 1

    def report(label: tuple, result: dict) -> None:
        note = f"reused from {result['ran_at']}" if result.get("reused") else f"{result['seconds']} s"
        if result.get("shared_with"):
            note = f"shared with {result['shared_with']}"
        note += ", run again alone" if result.get("reran_alone") else ""
        where = f"{label[0]} " if several else ""
        print(f"{'PASS' if result['ok'] else 'FAIL'} {where}{result['id']}: {result['detail']} ({note})", flush=True)

    def short_probe(control):
        return not (control["id"] in previews or control.get("full") or "no-regressions" in control.get("expect", {}))

    jobs, shared = [], {}
    for state in states:
        task, controls = state["task"], state["controls"]
        state["digest"] = dir_digest(task)
        state["image"] = f"relai-controls-{task.name}:{dir_digest(task / 'environment', frozenset())[:12]}"
        state["key"] = test_key(task, relai_dir)
        state["out"] = controls_record(relai_dir, state["key"])
        state["keys"] = control_keys(task, state["settings"], state["planned"])
        earlier, before = {}, {}
        if state["out"].is_file():
            try:
                before = json.loads(state["out"].read_text(encoding="utf-8"))
                earlier = {r["id"]: {**r, "reused": True, "ran_at": r.get("ran_at") or before.get("at")}
                           for r in before.get("controls") or []
                           if r.get("ok") and r.get("key") and r.get("key") == state["keys"].get(r.get("id"))}
            except (ValueError, AttributeError, TypeError, KeyError):
                earlier, before = {}, {}
        chosen = {c["id"] for c in controls}
        state["preview_key"] = hashlib.sha256((task / "task.toml").read_bytes()).hexdigest()
        if before.get("preview_key") != state["preview_key"]:
            for result in earlier.values():
                result.pop("preview", None)
        for cid in previews:
            if not earlier.get(cid, {}).get("preview"):
                earlier.pop(cid, None)
        if args.fresh:
            earlier = {control_id: result for control_id, result in earlier.items() if control_id not in chosen}
        else:
            for control in controls:
                if control["id"] == "first-command" and control["id"] not in earlier:
                    proof = profile_proof(relai_dir, task, control, state["settings"])
                    if proof:
                        earlier["first-command"] = proof
        state["earlier"], state["before"], state["results"] = earlier, before, {}
        pending = {}
        first = earlier.get("first-command", {})
        compare = not (args.only or args.preflight) and first.get("exit") and "reference" not in earlier
        if compare:
            print(f"{task.name}: first command exited {first['exit']}. Checking the reference before other controls.",
                  flush=True)
            state["after_reference"] = []
        for control in sorted(controls, key=short_probe):
            if control["id"] in earlier:
                state["results"][control["id"]] = earlier[control["id"]]
                report((task.name, control["id"]), earlier[control["id"]])
            else:
                settings = {**state["settings"], "preview": control["id"] in previews}
                label = (task.name, control["id"])
                if settings["preview"] and not args.fresh:
                    steps = (bool(control.get("solve")), control.get("patch"), control.get("script"))
                    if steps in pending:
                        shared.setdefault(pending[steps], []).append(control)
                        continue
                    pending[steps] = label
                job = (label, state["image"], task, settings, control)
                if compare and control["id"] != "reference":
                    state["after_reference"].append(job)
                else:
                    if compare:
                        settings["compare_start"] = True
                    jobs.append(job)
    engine = None
    failed_tasks = 0
    by_name = {state["task"].name: state for state in states}

    def publish(state: dict) -> None:
        nonlocal failed_tasks
        task, earlier = state["task"], state["earlier"]
        held = state.get("held", False)
        results = [{**state["results"][c["id"]], "key": state["keys"][c["id"]]}
                   for c in state["controls"] if c["id"] in state["results"]]
        carried = [earlier[c["id"]] for c in state["planned"] if c["id"] not in state["results"] and c["id"] in earlier]
        passed = sum(r["ok"] for r in results)
        record = {"task": state["key"], "digest": state["digest"], "at": at,
                  "engine": engine.cli if engine else state["before"].get("engine"),
                  "preview_key": state["preview_key"], "partial": bool(args.only) or held,
                  "ok": not held and passed == len(results), "controls": results + carried}
        out = state["out"]
        out.parent.mkdir(parents=True, exist_ok=True)
        if record["ok"] and not record["partial"] and (len(results) != len(state["planned"]) or
                                                       dir_digest(task) != state["digest"]):
            raise ValueError(f"{task.name}: task changed or controls incomplete, run controls again")
        if args.record and record["ok"]:
            try:
                record_validation(task, relai_dir, record)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                print(f"{task.name}: README not updated: {exc}", file=sys.stderr)
                failed_tasks += 1
        if not record["ok"]:
            failed_tasks += 1
        with tempfile.TemporaryDirectory(dir=out.parent) as folder:
            ready = Path(folder) / "record.tmp"
            ready.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            ready.replace(out)
        print(f"{task.name + ': ' if several else ''}{passed} of {len(results)} controls passed; "
              f"wrote {out}", flush=True)

    def finished(label: tuple, result: dict) -> list | None:
        report(label, result)
        state = by_name[label[0]]
        state["results"][label[1]] = result
        for other in shared.get(label, []):
            duplicate = {**result, "id": other["id"], "expected": other["expect"], "shared_with": label[1],
                         "seconds": 0.0}
            if result.get("preview"):
                ok, misses = verdict(other["expect"], result["scores"])
                duplicate.update(ok=ok, detail=misses or "as expected")
            state["results"][other["id"]] = duplicate
            report((label[0], other["id"]), duplicate)
        if label[1] == "reference" and "after_reference" in state:
            pending = state.pop("after_reference")
            if not result["ok"]:
                state["held"] = True
                print(f"{label[0]}: inspect first-command and reference in {state['out']} before grading.", flush=True)
            elif pending:
                return pending
        if state.get("held") or (len(state["results"]) == len(state["controls"])
                                and not (args.preflight and label[1] == "first-command")):
            publish(state)

    built = set()
    warned = False

    def execute(batch: list) -> None:
        nonlocal engine, warned
        if engine is None:
            engine = find_engine(args.engine)
        at_once = args.jobs if args.jobs and args.jobs > 0 else min(
            default_jobs(engine, state["settings"]) for state in states)
        if not warned:
            limits = [job[3] for job in batch]
            limits.extend(job[3] for state in states for job in state.get("after_reference", []))
            warned = warn_contention("validation", min(at_once, len(limits)), engine, limits)
        batch.sort(key=lambda job: not job[3].get("compare_start"))
        contexts = {job[1]: job[2] / "environment" for job in batch}
        builds = {tag: context for tag, context in contexts.items()
                  if tag not in built and (args.fresh or not engine.has_image(tag))}
        run_controls(engine, batch, builds, at_once, finished, None if args.fresh else relai_dir)
        built.update(builds)

    if args.preflight:
        first = [job for job in jobs if job[0][1] == "first-command"]
        if first:
            execute(first)
        for state in states:
            start = state["results"].get("first-command")
            if start and (not start["ok"] or start.get("exit") != 0):
                state["held"] = True
                print(f"{state['task'].name}: inspect first-command before grading", flush=True)
        jobs = [job for job in jobs if job[0][1] != "first-command" and not by_name[job[0][0]].get("held")]

    for state in states:
        if state.get("held") or len(state["results"]) == len(state["controls"]):
            publish(state)
    if jobs:
        execute(jobs)
    return 1 if failed_tasks else 0


if __name__ == "__main__":
    sys.exit(main())
