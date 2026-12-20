"""Build a common ancestor bundle and independent increments for a batch of starting commits."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from _common import file_sha256


def git(*args: str, cwd: Path | None = None) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:3])} failed: {proc.stderr.strip()[-400:]}")
    return proc.stdout


def link(source: Path, target: Path) -> None:
    try:
        target.hardlink_to(source)
    except OSError:
        shutil.copyfile(source, target)


class History:
    """Only the host-side packer can see other commits. Never copy its object database into an image."""

    def __init__(self, repo: Path, starts: list[str]):
        if not starts or not all(re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", s) for s in starts):
            raise RuntimeError("shared history needs full start commit ids")
        self.repo = repo.resolve()
        self.root = self.repo.parent / "history"
        self.root.mkdir(exist_ok=True)
        try:
            self.base = git("merge-base", "--octopus", *starts, cwd=repo).strip()
        except RuntimeError as exc:
            raise RuntimeError("no common ancestor found, omit --shared-history for independent starts") from exc
        self.starts = set(starts)
        self.bundle = self._pack(self.base)

    def _pack(self, start: str) -> Path:
        import fcntl
        name = self.base if start == self.base else f"{self.base}-{start}"
        path = self.root / f"{name}.bundle"
        checksum = path.with_suffix(".sha256")
        with path.with_suffix(".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if (path.is_file() and not path.is_symlink() and checksum.is_file()
                    and checksum.read_text().strip() == file_sha256(path)):
                return path
            with tempfile.TemporaryDirectory(dir=self.root) as folder:
                scratch = Path(folder)
                algorithm = ["--object-format=sha256"] if len(start) == 64 else []
                git("init", "--quiet", "--bare", *algorithm, cwd=scratch)
                (scratch / "objects/info/alternates").write_text(str(self.repo / "objects") + "\n")
                git("update-ref", "refs/heads/main", start, cwd=scratch)
                exclude = [] if start == self.base else ["^" + self.base]
                output = scratch / "pack.bundle"
                git("bundle", "create", str(output), "refs/heads/main", *exclude, cwd=scratch)
                output.chmod(0o444)
                (scratch / "sha256").write_text(file_sha256(output))
                output.replace(path)
                (scratch / "sha256").replace(checksum)
        return path

    def increment(self, start: str, folder: Path) -> bool:
        if start not in self.starts:
            raise RuntimeError("start is outside the shared batch")
        if start == self.base:
            return False
        git("merge-base", "--is-ancestor", self.base, start, cwd=self.repo)
        link(self._pack(start), folder / "start.bundle")
        return True


def checkout_tag(key: str, tag: str) -> bool:
    return bool(re.fullmatch(r"relai-history-" + re.escape(key.lower()) + r":[0-9a-f]{12}", tag))


def checkout_layers(base: str, profile: dict, commit: str) -> list[str]:
    workspace, user = profile["workspace"], profile["user"]
    quoted = shlex.quote(workspace)
    return [base, *(f"ENV {name}={json.dumps(value)}" for name, value in profile["env"].items()),
            "COPY repo.bundle /tmp/repo.bundle",
            f"RUN git clone -b main /tmp/repo.bundle {quoted} && rm /tmp/repo.bundle "
            f"&& git -C {quoted} remote remove origin && chown -R {shlex.quote(user)} {quoted}",
            f"WORKDIR {workspace}", *([f"USER {user}"] if user != "root" else []),
            f'RUN test "$(git rev-parse HEAD)" = {commit}']


def advance(start: str) -> str:
    return ("git fetch --no-tags /tmp/start.bundle refs/heads/main "
            f'&& test "$(git rev-parse FETCH_HEAD)" = {start} '
            "&& git merge-base --is-ancestor HEAD FETCH_HEAD && git reset --hard FETCH_HEAD "
            f'&& test "$(git rev-parse HEAD)" = {start}')


def apply_increment(bare: Path, increment: Path) -> str:
    """Require a single fast-forward of main, with no other refs in either input."""
    before = git("rev-parse", "refs/heads/main", cwd=bare).strip()
    if git("show-ref", cwd=bare).strip() != f"{before} refs/heads/main":
        raise RuntimeError("the shared bundle must contain only refs/heads/main")
    refs = git("bundle", "list-heads", str(increment), cwd=bare).splitlines()
    if len(refs) != 1 or refs[0].split()[1:] != ["refs/heads/main"]:
        raise RuntimeError("the increment must contain only refs/heads/main")
    git("fetch", "--quiet", "--no-tags", "--no-auto-gc", str(increment), "refs/heads/main:refs/heads/main", cwd=bare)
    return git("rev-parse", "refs/heads/main", cwd=bare).strip()
