#!/usr/bin/env python3
"""Check a repository profile: install the repository in a container, then run its commands offline.

Usage:
  python3 relai/bin/repo_profile.py <repo key> [--commit REV ... | --branch NAME] [--repeat N] [--plan]
          [--jobs N] [--shared-history] [--cpus N] [--memory-mb N]
          [--fresh] [--engine docker|podman]
  python3 relai/bin/repo_profile.py <repo key> --clean

A profile is relai/repos/<key>/profile.toml (docs/files.md, *A repository profile*): what every coding task
built from the repository <key> of [coding_evals].repos shares. This check takes the repository at --commit
(default: the tip of the branch its HEAD names, or of --branch), and:

  1. starts a container from the profile's image (or builds its dockerfile), copies the checkout to the
     workspace and runs `install` as the profile's user, with the network on;
  2. saves that container as an image, and keeps it for screen.py replay (see below);
  3. runs each of [commands], --repeat times each, as the profile's user with [env] set, every run in a
     fresh container from that image with no network;
  4. lists what install and the commands left or changed in the workspace (`git status --porcelain --ignored`).

It fails (exit 1) when the profile is malformed, install fails, or a command does not finish within its
timeout or cannot run (exit 126 or 127): an agent offline in a task would meet the same. A command that
exits with another code, or with different codes across repeats, is reported as a notice, since tests that
fail or flake at this commit belong in known_failures. Left files are a notice too: a task lists them in
ignore_changes, or the profile stops creating them.

--plan prints the steps and runs nothing. Otherwise it writes relai/work/profiles/<key>.json with the
profile's digest, the commit and every result. The source repository is never changed: the check works from
a bare copy under relai/work/screening/<key>/repo.git, which screen.py shares. It needs git and a docker- or
podman-compatible container engine, removes its containers (also on Ctrl-C or SIGTERM; after a kill -9 or
a crash, remove `relai-controls-*` containers by hand), and calls no model.

Repeat --commit for distinct preselected starts. --jobs bounds concurrent checks (default one).
With --shared-history, prepare a common ancestor layer once, then advance each private checkout
with its own increment before install. Use the same starts and flag with scaffold.py for layer reuse.
The first commit supplies the usual profile and kept image. Extra starts get temporary installs and
their own offline results under starts in the same record. --cpus and --memory-mb limit each offline
command. Use the same limits as the tasks.

The installed image is kept so the same install is not repeated: screen.py replay starts from it when the
profile's base image (by content, so a tag that moved counts as changed; for a profile Dockerfile, the
files beside it), [env], install, workspace and user are unchanged and the commit is the same. When the
profile lists install_files (the files install reads, such as a lockfile and its manifest), an image is
reused for any commit where those files are identical, and replay first removes from the workspace every
file the image's commit tracks that the replayed tree does not hold. This check reuses a kept image while
the commit and setup both match. Use --fresh to install again. At most 3 images are kept per
repository, listed in relai/work/screening/<key>/prepared.json. For an image profile the last shared
checkout before install is kept beside them in history-image.json. --clean removes both kinds of images. Install and the
commands are the repository's own code: they run only inside the container.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import REPO_KEY_RE, dir_digest, file_sha256, evals_config, exit_on_sigterm, fail, load_json, load_profile, profile_digest, profile_dir, relai_root, repo_root
from _history import History, advance, checkout_layers, checkout_tag, git, link
from controls import Engine, Stoppable, find_engine, warn_contention

INSTALL_TIMEOUT = 3600
KEPT_IMAGES = 3


def repo_location(relai_dir: Path, key: str) -> str:
    """The URL or absolute path [coding_evals].repos gives for a key; a relative path is relative to the project."""
    repos = (evals_config(relai_dir).get("coding_evals") or {}).get("repos") or {}
    value = repos.get(key)
    if not isinstance(value, str) or not value:
        fail(f"relai.toml [coding_evals].repos has no entry for {key!r}")
    if "://" in value or value.startswith("git@"):
        return value
    return str((repo_root(relai_dir) / value).resolve())


def source_repo(relai_dir: Path, key: str, fetch: bool = True) -> Path:
    """A bare copy of the repository under work/screening/<key>/repo.git, fetched from its recorded location."""
    import fcntl
    git_dir = relai_dir / "work" / "screening" / key / "repo.git"
    location = repo_location(relai_dir, key)
    git_dir.parent.mkdir(parents=True, exist_ok=True)
    with open(git_dir.parent / "repo.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (git_dir / "HEAD").is_file():
            shutil.rmtree(git_dir, ignore_errors=True)
            git("clone", "--quiet", "--bare", "--", location, str(git_dir))
        elif fetch:
            git("fetch", "--quiet", "--prune", "--", location, "+refs/heads/*:refs/heads/*", cwd=git_dir)
    return git_dir


def branch_tip(relai_dir: Path, key: str, git_dir: Path, branch: str | None = None) -> tuple[str, str]:
    """The branch to read and its commit: the named one, else the one the repository's HEAD names now."""
    if not branch:
        try:
            listed = git("ls-remote", "--symref", "--", repo_location(relai_dir, key), "HEAD")
        except RuntimeError:
            listed = ""
        named = [line.split()[1] for line in listed.splitlines() if line.startswith("ref: refs/heads/")]
        branch = named[0].removeprefix("refs/heads/") if named else git("symbolic-ref", "--short", "HEAD", cwd=git_dir).strip()
    try:
        return branch, git("rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}", cwd=git_dir).strip()
    except RuntimeError:
        raise RuntimeError(f"the copy of {key} has no branch {branch!r}; name one with --branch")


def checkout(git_dir: Path, commit: str, dest: Path) -> None:
    git("clone", "--quiet", "--no-checkout", "--", str(git_dir), str(dest))
    git("checkout", "--quiet", "--detach", commit, cwd=dest)


def base_image(engine: Engine, relai_dir: Path, key: str, profile: dict) -> tuple[str, bool]:
    """The image a prepared container starts from, and whether this call built it."""
    if profile["image"]:
        return profile["image"], False
    folder = profile_dir(relai_dir, key)
    tag = f"relai-profile-{key.lower()}:{uuid.uuid4().hex[:12]}"
    code, out = engine.call("build", "-t", tag, "-f", str(folder / profile["dockerfile"]), str(folder))
    if code != 0:
        raise RuntimeError(f"building {profile['dockerfile']} failed: {out.strip()[-800:]}")
    return tag, True


def prepared_path(relai_dir: Path, key: str) -> Path:
    return relai_dir / "work" / "screening" / key / "prepared.json"


def install_key(engine: Engine, relai_dir: Path, key: str, profile: dict, git_dir: Path, commit: str) -> str:
    """What an installed image depends on: the base image's content id (or, for a profile Dockerfile, every
    file beside it except profile.toml), env, install, workspace and user, and either the commit or, with
    install_files, those files' contents at the commit."""
    built_from = dir_digest(profile_dir(relai_dir, key), frozenset({"profile.toml"})) \
        if profile.get("dockerfile") else engine.image_id(profile["image"])
    files = [subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{commit}:{path}"], cwd=git_dir,
                            capture_output=True, text=True).stdout.strip() for path in profile["install_files"]]
    reads = [built_from, profile["env"], profile["install"], profile["workspace"], profile["user"],
             files if profile["install_files"] else commit]
    return hashlib.sha256(json.dumps(reads, sort_keys=True).encode()).hexdigest()[:16]


def installed(engine: Engine, relai_dir: Path, key: str, profile: dict, git_dir: Path, commit: str,
              fresh: bool = False, exact: bool = False) -> tuple[str, str, dict]:
    """An installed image for this commit, the commit it was installed at, and what install reported. A kept
    image is reused while what it depends on is unchanged; at most KEPT_IMAGES are kept per repository."""
    path, wanted = prepared_path(relai_dir, key), install_key(engine, relai_dir, key, profile, git_dir, commit)
    path.parent.mkdir(parents=True, exist_ok=True)
    import fcntl
    with open(path.parent / "prepared.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        kept = [entry for entry in (load_json(path) if path.is_file() else []) if engine.has_image(entry["image"])]
        match = next((entry for entry in kept if entry["key"] == wanted), None)
        history = profile.get("history")
        if (match and not fresh and (not exact or match["commit"] == commit)
                and (not history or match.get("shared_base") == history.base)):
            reused = {"exit": 0, "seconds": 0.0, "output_tail": "", "reused_from": match["at"]}
            if "left" in match:
                reused["left"] = list(match["left"])
            return match["image"], match["commit"], reused
        image, result = prepare_start(engine, relai_dir, key, profile, git_dir, commit)
        if match:
            engine.remove_image(match["image"])
            kept.remove(match)
        kept.append({"key": wanted, "image": image, "commit": commit, "left": result.get("left", []),
                     **({"shared_base": history.base} if history else {}),
                     "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        for entry in kept[:-KEPT_IMAGES]:
            engine.remove_image(entry["image"])
        path.write_text(json.dumps(kept[-KEPT_IMAGES:], indent=1) + "\n", encoding="utf-8")
        return image, commit, result


def remove_checkout(engine: Engine, key: str, record: dict) -> bool:
    tag = record.get("image", "")
    if checkout_tag(key, tag) and engine.has_image(tag) and engine.image_id(tag) == record.get("id"):
        engine.remove_image(tag)
        return True
    return False


def clean(engine: Engine, relai_dir: Path, key: str) -> int:
    path = prepared_path(relai_dir, key)
    entries = load_json(path) if path.is_file() else []
    for entry in entries:
        engine.remove_image(entry["image"])
    path.unlink(missing_ok=True)
    checkout = path.with_name("history-image.json")
    if checkout.is_file():
        removed = remove_checkout(engine, key, load_json(checkout))
        checkout.unlink()
        return len(entries) + int(removed)
    return len(entries)


def prepare_start(engine: Engine, relai_dir: Path, key: str, profile: dict, git_dir: Path,
                  commit: str) -> tuple[str, dict]:
    with tempfile.TemporaryDirectory(prefix="relai-install-") as folder:
        tree = Path(folder) / "tree"
        if "history" in profile:
            tree.mkdir()
            profile["history"].increment(commit, tree)
        else:
            checkout(git_dir, commit, tree)
        return prepare(engine, relai_dir, key, profile, tree, commit)


def prepare(engine: Engine, relai_dir: Path, key: str, profile: dict, tree: Path,
            commit: str) -> tuple[str, dict]:
    """An image holding the checkout at the workspace with `install` done, and what install reported."""
    shared = profile.get("history_image")
    base, built = (shared, False) if shared else base_image(engine, relai_dir, key, profile)
    workspace, user = profile["workspace"], profile["user"]
    name = None
    began = time.monotonic()
    try:
        name = engine.start(base, network=True, env=profile["env"])
        if shared:
            delta = (tree / "start.bundle").is_file()
            if delta:
                engine.copy(name, tree, "/tmp")
            command = advance(commit) if delta else f'test "$(git rev-parse HEAD)" = {commit}'
            code, output = engine.run(name, command, user=user, workdir=workspace)
            if code != 0:
                raise RuntimeError(f"cannot reconstruct {commit}: {output.strip()[-600:]}")
            if delta and engine.run(name, "rm /tmp/start.bundle")[0] != 0:
                raise RuntimeError("cannot remove the start bundle before install")
        else:
            engine.run(name, f"mkdir -p {shlex.quote(workspace)}")
            engine.copy(name, tree, workspace)
            engine.run(name, f"chown -R {shlex.quote(user)} {shlex.quote(workspace)}")
        result = {"exit": 0, "seconds": 0.0, "output_tail": ""}
        if profile["install"]:
            code, output = engine.run(name, profile["install"], user=user, workdir=workspace, timeout=INSTALL_TIMEOUT)
            result = {"exit": code, "seconds": round(time.monotonic() - began, 1), "output_tail": output.strip()[-800:]}
            if code != 0:
                raise RuntimeError(f"install failed (exit {code}): {output.strip()[-600:]}")
        code, listed = engine.run(name, "git status --porcelain --ignored", user=user, workdir=workspace)
        if code != 0:
            raise RuntimeError(f"`git status` failed in the container (exit {code}); the image needs git: "
                               f"{listed.strip()[-300:]}")
        result["left"] = [line for line in listed.splitlines() if line.strip()]
        tag = f"relai-prepared-{key.lower()}:{uuid.uuid4().hex[:12]}"
        engine.commit(name, tag)
        return tag, result
    finally:
        if name:
            engine.remove(name)
        if built:
            engine.remove_image(base)


def offline_run(engine: Engine, image: str, profile: dict, command: dict | None) -> dict:
    """One command in a fresh container with no network, and what the workspace holds afterwards that the
    commit does not: untracked, ignored and changed paths."""
    name = engine.start(image, env=profile["env"], **profile.get("limits", {}))
    try:
        result = {}
        if command:
            began = time.monotonic()
            code, output = engine.run(name, command["command"], user=profile["user"], workdir=profile["workspace"],
                                      timeout=command["timeout_sec"])
            result = {"exit": code, "seconds": round(time.monotonic() - began, 1), "output_tail": output.strip()[-600:]}
        code, listed = engine.run(name, "git status --porcelain --ignored", user=profile["user"],
                                  workdir=profile["workspace"])
        if code != 0:
            raise RuntimeError(f"`git status` failed in the container (exit {code}); the image needs git: "
                               f"{listed.strip()[-300:]}")
        return {**result, "left": [line for line in listed.splitlines() if line.strip()]}
    finally:
        engine.remove(name)


def check(engine: Engine, relai_dir: Path, key: str, profile: dict, git_dir: Path, commit: str, repeat: int,
          fresh: bool = False) -> dict:
    image, _, install = installed(engine, relai_dir, key, profile, git_dir, commit, fresh=fresh, exact=True)
    return check_commands(engine, image, profile, install, repeat)


def check_commands(engine: Engine, image: str, profile: dict, install: dict, repeat: int) -> dict:
    install = dict(install)
    after_install = install.pop("left") if "left" in install else offline_run(engine, image, profile, None)["left"]
    results, failed, left = {}, [], []
    for command_id, command in profile["commands"].items():
        runs = [offline_run(engine, image, profile, command) for _ in range(repeat)]
        left += [line for run in runs for line in run.pop("left") if line not in after_install]
        codes = [run["exit"] for run in runs]
        results[command_id] = {"command": command["command"], "runs": runs}
        if None in codes:
            failed.append(f"{command_id} did not finish within {command['timeout_sec']:g} s offline")
        elif any(code in (126, 127) for code in codes):
            failed.append(f"{command_id} could not run (exit {codes[0]})")
    return {"install": install, "commands": results, "failed": failed, "left_by_install": after_install,
            "left_by_commands": sorted(set(left))}


def report_commands(outcome: dict) -> None:
    for command_id, result in outcome["commands"].items():
        codes = [run["exit"] for run in result["runs"]]
        shown = ", ".join("timeout" if code is None else str(code) for code in codes)
        seconds = max(run["seconds"] for run in result["runs"])
        print(f"{command_id}: exit {shown} ({seconds} s)")
        for run in result["runs"]:
            if run["exit"] != 0 and run.get("output_tail"):
                print(f"  {command_id} failure at {outcome['commit'][:12]}: {json.dumps(run['output_tail'])}",
                      flush=True)
        if len(set(codes)) > 1:
            print(f"  notice: {command_id} gave different exit codes across repeats; find the unstable tests and "
                  "list them in known_failures")
        elif codes[0] not in (0, None, 126, 127):
            print(f"  notice: {command_id} exits {codes[0]} at this commit. Investigate now and compare "
                  "with the reference fix before grading this start.", flush=True)
    for label, lines in (("install", outcome["left_by_install"]), ("the commands", outcome["left_by_commands"])):
        if lines:
            print(f"  notice: {label} left or changed {len(lines)} path(s) in the workspace: "
                  + ", ".join(line[3:] for line in lines[:8]) + (" ..." if len(lines) > 8 else ""))
    for failure in outcome["failed"]:
        print(f"FAIL {failure}")


def shared_checks(engine: Engine, relai_dir: Path, key: str, profile: dict, git_dir: Path, commits: list[str],
                  repeat: int, fresh: bool, jobs: int) -> dict:
    history = History(git_dir, commits)
    tag = f"relai-history-{key.lower()}:{uuid.uuid4().hex[:12]}"
    print(f"Shared base {history.base} for {len(commits)} starts", flush=True)
    base, built = base_image(engine, relai_dir, key, profile)
    source_id = engine.image_id(base) if not built else None
    try:
        layers = checkout_layers(f"FROM {base}", profile, history.base)
        with tempfile.TemporaryDirectory(dir=history.root) as folder:
            context = Path(folder)
            link(history.bundle, context / "repo.bundle")
            recipe = "\n".join(layers) + "\n"
            (context / "Dockerfile").write_text(recipe)
            bundle_hash = file_sha256(context / "repo.bundle")
            engine.build(context, tag)
    finally:
        if built:
            engine.remove_image(base)
    keep = False
    try:
        shared = dict(profile, history=history, history_image=tag)
        results = check_starts(engine, relai_dir, key, shared, git_dir, commits, repeat, fresh, jobs)
        if source_id and all(row["ok"] for row in results.values()) and engine.image_id(base) == source_id:
            record = {"image": tag, "id": engine.image_id(tag), "source": source_id,
                      "recipe": hashlib.sha256(recipe.encode()).hexdigest(), "commit": history.base, "bundle": bundle_hash}
            path = prepared_path(relai_dir, key).with_name("history-image.json")
            previous = load_json(path) if path.is_file() else {}
            with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                temp = Path(folder) / path.name
                temp.write_text(json.dumps(record, indent=1) + "\n")
                temp.replace(path)
            keep = True
            if previous:
                remove_checkout(engine, key, previous)
        return results
    finally:
        if not keep:
            engine.remove_image(tag)


def check_starts(engine: Engine, relai_dir: Path, key: str, profile: dict, git_dir: Path, commits: list[str],
                 repeat: int, fresh: bool, jobs: int) -> dict:
    engine = Stoppable(engine)

    def run(commit):
        if commit == commits[0]:
            outcome = check(engine, relai_dir, key, profile, git_dir, commit, repeat, fresh=fresh)
        else:
            image, install = prepare_start(engine, relai_dir, key, profile, git_dir, commit)
            try:
                outcome = check_commands(engine, image, profile, install, repeat)
            finally:
                engine.remove_image(image)
        return {"commit": commit, **({"shared_base": profile["history"].base} if "history" in profile else {}),
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "ok": not outcome["failed"], **outcome}

    if len(commits) == 1:
        outcome = run(commits[0])
        report_commands(outcome)
        return {commits[0]: outcome}
    results = {}
    with ThreadPoolExecutor(max_workers=min(jobs, len(commits))) as pool:
        try:
            pending = {pool.submit(run, commit): commit for commit in commits}
            for future in as_completed(pending):
                commit = pending[future]
                print(f"Start {commit}", flush=True)
                try:
                    results[commit] = future.result()
                    report_commands(results[commit])
                except RuntimeError as exc:
                    print(f"FAIL {key} at {commit}: {exc}", flush=True)
                    results[commit] = {"commit": commit, "ok": False, "failed": [str(exc)]}
        except BaseException:
            engine.stop()
            raise
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("key", help="a key of [coding_evals].repos with relai/repos/<key>/profile.toml")
    parser.add_argument("--commit", action="append", help="commit to check, repeat for multiple starts")
    parser.add_argument("--shared-history", action="store_true", help="share a base checkout across starts")
    parser.add_argument("--jobs", type=int, default=1, help="concurrent start checks (default 1)")
    parser.add_argument("--cpus", type=float, help="CPU limit per offline command")
    parser.add_argument("--memory-mb", type=int, help="memory limit per offline command in MiB")
    parser.add_argument("--branch", help="the branch whose tip to check (default: the one the repository's HEAD names)")
    parser.add_argument("--repeat", type=int, default=1, help="run each command this many times (default 1)")
    parser.add_argument("--fresh", action="store_true", help="reinstall even when an unchanged installed image exists")
    parser.add_argument("--plan", action="store_true", help="print the steps; run nothing")
    parser.add_argument("--clean", action="store_true", help="remove the installed images kept for this "
                                                             "repository; run nothing else")
    parser.add_argument("--engine", help="the container CLI (default: docker, else podman)")
    parser.add_argument("--relai-dir")
    args = parser.parse_args()
    if args.jobs < 1 or any(v is not None and (not math.isfinite(v) or v <= 0)
                            for v in (args.cpus, args.memory_mb)):
        parser.error("jobs, cpus and memory-mb must be positive")
    if args.commit and args.branch:
        parser.error("use --commit or --branch")
    exit_on_sigterm()
    relai_dir = relai_root(args.relai_dir)
    if not REPO_KEY_RE.match(args.key):
        parser.error(f"{args.key!r} is not a repository key")
    profile, problems = load_profile(relai_dir, args.key)
    if not profile and not problems:
        problems = [f"{profile_dir(relai_dir, args.key) / 'profile.toml'} does not exist"]
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1
    limits = {k: v for k, v in {"cpus": args.cpus, "memory_mb": args.memory_mb}.items() if v is not None}
    profile["limits"] = limits
    if args.plan:
        if args.commit:
            print(f"starts: {', '.join(args.commit)} (up to {args.jobs} at once)")
        if args.shared_history:
            print("share the common ancestor across distinct starts")
        print(f"image: {profile['image'] or 'built from ' + profile['dockerfile']}; workspace {profile['workspace']}; "
              f"user {profile['user']}")
        print(f"install (network on): {profile['install'] or 'none'}")
        for command_id, command in profile["commands"].items():
            print(f"{command_id} (offline, timeout {command['timeout_sec']:g} s, x{args.repeat}): {command['command']}")
        return 0
    if args.clean:
        print(f"removed {clean(find_engine(args.engine), relai_dir, args.key)} installed image(s)")
        return 0
    if not shutil.which("git"):
        fail("git is not on PATH")
    try:
        git_dir = source_repo(relai_dir, args.key)
        tips = args.commit or [branch_tip(relai_dir, args.key, git_dir, args.branch)[1]]
        commits = list(dict.fromkeys(git("rev-parse", "--verify", "--end-of-options", f"{tip}^{{commit}}",
                                         cwd=git_dir).strip() for tip in tips))
    except RuntimeError as exc:
        fail(str(exc))
    engine = find_engine(args.engine)
    workers = min(args.jobs, len(commits))
    warn_contention("profiling", workers, engine, [limits] * workers)
    digest = profile_digest(relai_dir, args.key)
    try:
        run = shared_checks if args.shared_history and len(commits) > 1 else check_starts
        results = run(engine, relai_dir, args.key, profile, git_dir, commits, max(1, args.repeat), args.fresh, args.jobs)
    except (OSError, RuntimeError) as exc:
        print(f"FAIL {args.key}: {exc}")
        return 1
    commit = commits[0]
    ok = all(row["ok"] for row in results.values())
    record = {"repo": args.key, "profile": digest, "engine": engine.cli, "limits": limits,
              "repeat": max(1, args.repeat), **results.pop(commit), "starts": results}
    out = relai_dir / "work" / "profiles" / f"{args.key}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        path = Path(folder) / out.name
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        path.replace(out)
    print(f"{'PASS' if ok else 'FAIL'}: profile {args.key} at {commit[:12]}; wrote {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
