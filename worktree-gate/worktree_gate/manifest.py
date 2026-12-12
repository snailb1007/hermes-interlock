"""``orchestration.json`` v2: validation, defaults, and the restricted repo overlay."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import ContractError

PRESET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
BOARD_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
RELATIVE_PATH = re.compile(r"^(?!/)(?!(.*/)?\.\.(/|$)).+$")
SUPPORTED_VERSIONS = (1, 2)

# Host-only keys: an overlay that can set these could escalate privileges
# (secret env passthrough, arbitrary cleanup commands, unserialized runs).
OVERLAY_ALLOWED = frozenset({"command", "workdir", "timeout_seconds"})
HOST_ONLY = frozenset({"env_by_profile", "cleanup_hooks", "lock_free"})

REQUIRED = ("schema_version", "board_slug", "repo_root", "base_ref", "presets")


@dataclass
class Preset:
    name: str
    command: str
    workdir: str = ""
    timeout_seconds: int = 0
    lock_free: bool = False
    cleanup_hooks: tuple[str, ...] = ()
    env_by_profile: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    source: str = "host"


@dataclass
class Manifest:
    schema_version: int
    board_slug: str
    repo_root: Path
    base_ref: str
    presets: dict[str, Preset]
    project_id: str = ""
    worktree_dir: str = ".worktrees"
    branch_prefix: str = "wt/"
    integrate: Mapping[str, Any] = field(default_factory=dict)
    overlay_used: bool = False


def _require(condition: bool, code: str, detail: str = "") -> None:
    if not condition:
        raise ContractError(code, detail)


def _validate_preset(name: str, body: Mapping[str, Any], *, overlay: bool) -> None:
    _require(bool(PRESET_NAME.match(name)), "MANIFEST_INVALID", f"preset name {name!r}")
    _require(isinstance(body, Mapping), "MANIFEST_INVALID", f"preset {name!r} is not an object")
    if overlay:
        extra = set(body) - OVERLAY_ALLOWED
        _require(not extra, "OVERLAY_FORBIDDEN", f"preset {name!r} sets {sorted(extra)}")
    command = body.get("command")
    _require(isinstance(command, str) and command.strip() != "", "MANIFEST_INVALID", f"preset {name!r} command")
    workdir = body.get("workdir")
    if workdir is not None:
        _require(
            isinstance(workdir, str) and bool(RELATIVE_PATH.match(workdir)),
            "MANIFEST_INVALID",
            f"preset {name!r} workdir must be relative without '..'",
        )
    timeout = body.get("timeout_seconds")
    if timeout is not None:
        _require(
            isinstance(timeout, int) and 10 <= timeout <= 7200, "MANIFEST_INVALID", f"preset {name!r} timeout_seconds"
        )


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError("MANIFEST_MISSING", str(path)) from exc
    except ValueError as exc:
        raise ContractError("MANIFEST_INVALID", f"{path}: {exc}") from exc


def load_overlay(repo_root: Path, base_ref: str, board: str) -> dict[str, Any] | None:
    """Read ``<base_ref>:.hermes/presets/<board>.json`` from git, if it exists."""
    import subprocess

    spec = f"{base_ref}:.hermes/presets/{board}.json"
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", spec],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise ContractError("MANIFEST_INVALID", f"overlay {spec}: {exc}") from exc
    return data if isinstance(data, dict) else None


def load_manifest(path: Path | str, *, overlay: Mapping[str, Any] | None = None) -> Manifest:
    """Validate a host manifest, merge an optional overlay, materialize defaults."""
    raw = load_json(Path(path))
    for key in REQUIRED:
        _require(key in raw, "MANIFEST_INVALID", f"missing {key}")
    version = raw.get("schema_version")
    _require(version in SUPPORTED_VERSIONS, "MANIFEST_UNSUPPORTED_VERSION", str(version))
    board = raw["board_slug"]
    _require(isinstance(board, str) and bool(BOARD_SLUG.match(board)), "MANIFEST_INVALID", "board_slug")
    repo_root = Path(str(raw["repo_root"]))
    _require(repo_root.is_absolute(), "MANIFEST_INVALID", "repo_root must be absolute")
    _require(isinstance(raw["base_ref"], str) and raw["base_ref"].startswith("refs/"), "MANIFEST_INVALID", "base_ref")

    presets: dict[str, Preset] = {}
    for name, body in (raw.get("presets") or {}).items():
        _validate_preset(name, body, overlay=False)
        presets[name] = Preset(
            name=name,
            command=str(body["command"]),
            workdir=str(body.get("workdir") or ""),
            timeout_seconds=int(body.get("timeout_seconds") or 0),
            lock_free=bool(body.get("lock_free", False)),
            cleanup_hooks=tuple(body.get("cleanup_hooks") or ()),
            env_by_profile={k: tuple(v) for k, v in (body.get("env_by_profile") or {}).items()},
            source="host",
        )

    overlay_used = False
    if overlay is not None:
        for name, body in (overlay.get("presets") or overlay).items():
            _validate_preset(name, body, overlay=True)
            _require(name not in presets, "PRESET_CONFLICT", name)
            overlay_used = True
            presets[name] = Preset(
                name=name,
                command=str(body["command"]),
                workdir=str(body.get("workdir") or ""),
                timeout_seconds=int(body.get("timeout_seconds") or 0),
                source="overlay",
            )

    _require(len(presets) >= 1, "MANIFEST_INVALID", "no presets after merge")
    worktree_dir = str(raw.get("worktree_dir") or ".worktrees")
    _require(bool(RELATIVE_PATH.match(worktree_dir)), "MANIFEST_INVALID", "worktree_dir")
    return Manifest(
        schema_version=2,
        board_slug=board,
        repo_root=repo_root,
        base_ref=str(raw["base_ref"]),
        presets=presets,
        project_id=str(raw.get("project_id") or ""),
        worktree_dir=worktree_dir,
        branch_prefix=str(raw.get("branch_prefix") or "wt/"),
        integrate=dict(raw.get("integrate") or {}),
        overlay_used=overlay_used,
    )
