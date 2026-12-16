"""The board manifest as batch-integrate reads it.

Modules in this repository may not import one another, so this is a read-only
view of ``orchestration.json``: the facts the runner and the PR gate need, and
nothing that would let a repo-authored file widen host privileges.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import ContractError

REQUIRED = ("schema_version", "board_slug", "repo_root", "base_ref", "presets")
SUPPORTED_VERSIONS = (1, 2)
RELATIVE_PATH = re.compile(r"^(?!/)(?!(.*/)?\.\.(/|$)).+$")
PR_METADATA_KEY = "pr_metadata"
INTEGRATE_KEY = "integrate"
WORKTREE_KEY = "worktree"


@dataclass(frozen=True)
class Preset:
    """One declared verification command."""

    name: str
    command: str
    workdir: str = ""
    timeout_seconds: int = 0


@dataclass(frozen=True)
class BoardManifest:
    """A validated board manifest and the PR block it declares."""

    path: Path
    slug: str
    repo_root: Path
    base_ref: str
    presets: Mapping[str, Preset]
    pr_metadata: Mapping[str, Any]


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise ContractError("MANIFEST_INVALID", detail)


def _read(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError("MANIFEST_MISSING", str(path)) from exc
    except ValueError as exc:
        raise ContractError("MANIFEST_INVALID", f"{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ContractError("MANIFEST_INVALID", f"{path}: not an object")
    return raw


def _preset(name: str, body: Any) -> Preset:
    _require(isinstance(body, Mapping), f"preset {name!r} is not an object")
    command = body.get("command")
    _require(isinstance(command, str) and command.strip() != "", f"preset {name!r} command")
    workdir = body.get("workdir")
    if workdir is not None:
        _require(isinstance(workdir, str) and bool(RELATIVE_PATH.match(workdir)), f"preset {name!r} workdir")
    timeout = body.get("timeout_seconds")
    if timeout is not None:
        _require(
            isinstance(timeout, int) and not isinstance(timeout, bool) and timeout >= 0,
            f"preset {name!r} timeout_seconds",
        )
    return Preset(name=name, command=str(command), workdir=str(workdir or ""), timeout_seconds=int(timeout or 0))


def _nested_pr_metadata(raw: Mapping[str, Any], parent_key: str) -> dict[str, Any]:
    parent = raw.get(parent_key)
    if parent is None:
        return {}
    _require(isinstance(parent, Mapping), f"{parent_key} is not an object")
    block = parent.get(PR_METADATA_KEY)
    if block is None:
        return {}
    _require(isinstance(block, Mapping), f"{parent_key}.{PR_METADATA_KEY} is not an object")
    return dict(block)


def _pr_metadata(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """``integrate.pr_metadata`` is the schema-valid block; legacy aliases fill gaps."""
    merged = _nested_pr_metadata(raw, WORKTREE_KEY)
    top = raw.get(PR_METADATA_KEY)
    if top is not None:
        _require(isinstance(top, Mapping), f"{PR_METADATA_KEY} is not an object")
        merged.update(top)
    merged.update(_nested_pr_metadata(raw, INTEGRATE_KEY))
    return merged


def load(path: str | Path) -> BoardManifest:
    """Validate one board manifest and materialize what the PR gate needs."""
    source = Path(path)
    raw = _read(source)
    for key in REQUIRED:
        _require(key in raw, f"missing {key}")
    version = raw["schema_version"]
    if isinstance(version, bool) or version not in SUPPORTED_VERSIONS:
        raise ContractError("MANIFEST_UNSUPPORTED_VERSION", str(version))
    slug = raw["board_slug"]
    _require(isinstance(slug, str) and slug.strip() != "", "board_slug")
    repo_root = Path(str(raw["repo_root"]))
    _require(repo_root.is_absolute(), "repo_root must be absolute")
    repo_root = repo_root.resolve()
    base_ref = raw["base_ref"]
    _require(isinstance(base_ref, str) and base_ref.strip() != "", "base_ref")
    declared = raw["presets"]
    _require(isinstance(declared, Mapping) and len(declared) >= 1, "no presets declared")
    presets = {str(name): _preset(str(name), body) for name, body in declared.items()}
    return BoardManifest(
        path=source,
        slug=slug,
        repo_root=repo_root,
        base_ref=base_ref,
        presets=presets,
        pr_metadata=_pr_metadata(raw),
    )


def load_board(board: str, root: Path | None = None) -> BoardManifest:
    """Load ``<hermes_root>/kanban/boards/<board>/orchestration.json``."""
    from . import config

    return load(config.board_manifest_path(board, root))
