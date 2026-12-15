"""Materialize and repair task worktrees from the board manifest.

``prepare`` is the only place that creates a task worktree, so a host without
shell hooks still gets one: when no manifest exists the Python defaults
(``.worktrees``, ``wt/``, ``HEAD``) are used. ``heal`` re-attaches a missing
worktree and re-registers a stale one, but refuses to touch a worktree that
carries commits beyond the base ref.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .errors import ContractError

TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True)
class Layout:
    """Where a task worktree lives and which commit it starts from."""

    repo_root: Path
    worktree_dir: str = ".worktrees"
    branch_prefix: str = "wt/"
    base_ref: str = "HEAD"

    def path_for(self, task: str) -> Path:
        return (self.repo_root / self.worktree_dir / task).resolve()

    def branch_for(self, task: str) -> str:
        prefix = self.branch_prefix.strip("/")
        return f"{prefix}/{task}" if prefix else task


@dataclass(frozen=True)
class Outcome:
    """What a command did: ``created``, ``reattached``, ``unchanged``, ``healthy`` or ``dirty``."""

    path: Path
    branch: str
    action: str


def _oneline(text: str) -> str:
    return " ".join(str(text).split()) or "no output"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


def _fail(code: str, what: str, proc: subprocess.CompletedProcess) -> ContractError:
    raw = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
    return ContractError(code, f"{what}: {_oneline(raw)}")


def validate_task(task: str) -> None:
    """Refuse task ids that are not safe worktree or filename segments."""
    if not TASK_ID.match(task or ""):
        raise ContractError("TASK_INVALID", repr(task))


_validate_task = validate_task


def _branch_ref(branch: str) -> str:
    return f"refs/heads/{branch}"


def _describe(branch_ref: str) -> str:
    return branch_ref or "a detached HEAD"


def discover_repo_root(start: Path | None = None) -> Path:
    """The enclosing git work tree, used when no manifest names one."""
    base = (start or Path.cwd()).resolve()
    proc = _git(base, "rev-parse", "--show-toplevel")
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ContractError("MANIFEST_INVALID", "no repo: pass --repo or run inside a git work tree")
    return Path(proc.stdout.strip()).resolve()


def _ensure_repo(layout: Layout) -> None:
    if not layout.repo_root.is_dir():
        raise ContractError("MANIFEST_INVALID", f"repo_root {layout.repo_root} is not a directory")
    proc = _git(layout.repo_root, "rev-parse", "--is-inside-work-tree")
    if proc.returncode != 0 or proc.stdout.strip() != "true":
        raise ContractError("MANIFEST_INVALID", f"{layout.repo_root} is not a git work tree")


def _worktree_entries(repo: Path) -> dict[Path, str]:
    """Map every registered worktree path to its branch ref (``""`` when detached)."""
    proc = _git(repo, "worktree", "list", "--porcelain")
    if proc.returncode != 0:
        raise _fail("WORKTREE_INTERRUPTED", "git worktree list", proc)
    entries: dict[Path, str] = {}
    current: Path | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            current = Path(line[len("worktree ") :]).resolve()
            entries[current] = ""
        elif line.startswith("branch ") and current is not None:
            entries[current] = line[len("branch ") :]
        elif not line.strip():
            current = None
    return entries


def _prune(repo: Path) -> None:
    proc = _git(repo, "worktree", "prune")
    if proc.returncode != 0:
        raise _fail("WORKTREE_INTERRUPTED", "git worktree prune", proc)


def _resolve_base(layout: Layout) -> str:
    proc = _git(layout.repo_root, "rev-parse", "--verify", "--quiet", f"{layout.base_ref}^{{commit}}")
    commit = proc.stdout.strip()
    if proc.returncode != 0 or not commit:
        raise ContractError("MANIFEST_INVALID", f"base ref {layout.base_ref} does not resolve to a commit")
    return commit


def _branch_commit(repo: Path, branch: str) -> str | None:
    proc = _git(repo, "rev-parse", "--verify", "--quiet", _branch_ref(branch))
    return proc.stdout.strip() or None


def _ahead_count(repo: Path, base: str, rev: str) -> int:
    proc = _git(repo, "rev-list", "--count", f"{base}..{rev}")
    if proc.returncode != 0:
        raise _fail("WORKTREE_INTERRUPTED", f"git rev-list {base}..{rev}", proc)
    return int(proc.stdout.strip() or 0)


def _is_dirty(repo: Path) -> bool:
    proc = _git(repo, "status", "--porcelain")
    if proc.returncode != 0:
        raise _fail("WORKTREE_INTERRUPTED", f"git status in {repo}", proc)
    return bool(proc.stdout.strip())


def _owner(entries: dict[Path, str], branch: str) -> Path | None:
    return next((path for path, ref in entries.items() if ref == _branch_ref(branch)), None)


def _discard_partial(repo: Path, path: Path) -> None:
    """Undo a half-finished ``git worktree add``; only ever called for a path we created."""
    _git(repo, "worktree", "remove", "--force", str(path))
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.exists():
        shutil.rmtree(path, ignore_errors=True)
    _git(repo, "worktree", "prune")


def _add(layout: Layout, path: Path, opts: list[str], start: str | None, action: str, branch: str) -> Outcome:
    existed = path.exists()
    tail = [str(path)] + ([start] if start is not None else [])
    proc = _git(layout.repo_root, "worktree", "add", *opts, *tail)
    if proc.returncode == 0:
        return Outcome(path, branch, action)
    if not existed:
        _discard_partial(layout.repo_root, path)
    raise _fail("WORKTREE_CREATE_FAILED", f"git worktree add {path}", proc)


def prepare(task: str, layout: Layout) -> Outcome:
    """Create the task worktree once; later runs report it unchanged."""
    _validate_task(task)
    path = layout.path_for(task)
    branch = layout.branch_for(task)
    _ensure_repo(layout)
    entry = _worktree_entries(layout.repo_root).get(path)
    if path.exists():
        if entry is None:
            raise ContractError("WORKTREE_INTERRUPTED", f"{path} exists and is not a registered worktree")
        if entry != _branch_ref(branch):
            raise ContractError("WORKTREE_INTERRUPTED", f"{path} is on {_describe(entry)}, expected {branch}")
        return Outcome(path, branch, "unchanged")
    _prune(layout.repo_root)
    owner = _owner(_worktree_entries(layout.repo_root), branch)
    if owner is not None:
        raise ContractError("WORKTREE_INTERRUPTED", f"branch {branch} is already checked out at {owner}")
    if _branch_commit(layout.repo_root, branch) is not None:
        return _add(layout, path, [], branch, "reattached", branch)
    return _add(layout, path, ["-b", branch], _resolve_base(layout), "created", branch)


def heal(task: str, layout: Layout) -> Outcome:
    """Recreate a missing worktree or re-register a stale one, never discarding work."""
    _validate_task(task)
    path = layout.path_for(task)
    branch = layout.branch_for(task)
    _ensure_repo(layout)
    _prune(layout.repo_root)
    entry = _worktree_entries(layout.repo_root).get(path)
    if path.exists():
        if entry is None:
            proc = _git(layout.repo_root, "worktree", "repair", str(path))
            entry = _worktree_entries(layout.repo_root).get(path)
            if proc.returncode != 0 or entry is None:
                raise ContractError("WORKTREE_INTERRUPTED", f"{path} exists and could not be re-registered")
        if entry != _branch_ref(branch):
            raise ContractError("WORKTREE_INTERRUPTED", f"{path} is on {_describe(entry)}, expected {branch}")
        ahead = _ahead_count(path, _resolve_base(layout), "HEAD")
        if ahead:
            raise ContractError(
                "WORKTREE_DIVERGED",
                f"{path} has {ahead} commit(s) not in {layout.base_ref}; refusing to repair it",
            )
        return Outcome(path, branch, "dirty" if _is_dirty(path) else "healthy")
    owner = _owner(_worktree_entries(layout.repo_root), branch)
    if owner is not None:
        raise ContractError("WORKTREE_INTERRUPTED", f"branch {branch} is already checked out at {owner}")
    if _branch_commit(layout.repo_root, branch) is not None:
        return _add(layout, path, [], branch, "reattached", branch)
    return _add(layout, path, ["-b", branch], _resolve_base(layout), "created", branch)
