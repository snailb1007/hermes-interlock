"""Two-tier ``pre_tool_call`` policy.

Tier 1 (``always_enforced``) protects the orchestration contract itself —
evidence, gate code, gated task titles, operator-only actions, env overrides,
board database writes, and the workspace boundary. It runs for *every* profile,
including operator profiles, and is not covered by the kill switch.

Tier 2 (role policy) is the declarative per-profile part: orchestrator docs-only,
scout scratch-only, reviewer read-only, builder no-push. It is skipped when
``ROLE_GUARD_DISABLE``/``FLOW_GUARD_DISABLE`` is truthy.
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # package import when loaded as a plugin
    from . import shell_parser as sh
except ImportError:  # pragma: no cover - plain-module import (tests)
    import shell_parser as sh

TRUTHY = frozenset({"1", "true", "yes", "on"})
READ_TOOLS = frozenset({"read_file", "search_files"})
WRITE_TOOLS = frozenset({"write_file", "patch", "edit_file", "create_file", "apply_patch"})
READ_ONLY_GIT = frozenset(
    {
        "status",
        "diff",
        "log",
        "show",
        "rev-parse",
        "ls-files",
        "cat-file",
        "describe",
        "blame",
        "shortlog",
        "merge-base",
        "count-objects",
        "name-rev",
        "whatchanged",
    }
)
GATE_BINARIES = frozenset(
    {"hermes-gate", "hermes", "worktree_gate", "orchestration-preflight", "orchestration_control.py"}
)
SERENA_MUTATORS = re.compile(
    r"(?:serena[._-])?(?:replace|insert|delete|rename|write|create|edit)\w*_symbol", re.IGNORECASE
)

DEFAULT_ALWAYS_CONTROL = (
    r"orchestration\.json$",
    r"orchestration\.schema\.json$",
    r"orchestration-evidence(?:/|$)",
    r"(?:^|/)(?:role-guard|worktree-gate)\.yaml$",
)
DEFAULT_WORKER_CONTROL = (
    r"(?:^|/)(?:plugins|hooks|scripts|skills|schemas|kanban)(?:/|$)",
    r"(?:^|/)hermes-agent(?:/|$)",
    r"(?:^|/)(?:SOUL\.md|auth\.json|\.env)$",
    r"(?:^|/)config\.yaml$",
    r"(?:^|/)bin(?:/|$)",
)
DEFAULT_CONTROL_CODE = (
    r"(?:^|/)worktree_gate(?:/|$)",
    r"(?:^|/)plugins/(?:role-guard|worktree-gate|flow-guard)(?:/|$)",
    r"(?:^|/)scripts/orchestration_(?:control|guard)\.py$",
    r"(?:^|/)bin/(?:hermes-gate|orchestration-preflight)$",
)


@dataclass(frozen=True)
class Decision:
    """Outcome of one policy evaluation."""

    allowed: bool = True
    code: str = ""
    reason: str = ""

    @property
    def blocked(self) -> bool:
        return not self.allowed


def _deny(code: str, reason: str) -> Decision:
    return Decision(allowed=False, code=code, reason=reason)


@dataclass
class Config:
    enabled: bool = True
    shared_config_path: str = ""
    worker_profiles: tuple[str, ...] = ("orchestrator", "scout", "builder", "reviewer")
    operator_profiles: tuple[str, ...] = ("default",)
    orchestrator_write_globs: tuple[str, ...] = (".planning/**",)
    scratch_roots: tuple[str, ...] = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")
    always_control_patterns: tuple[str, ...] = DEFAULT_ALWAYS_CONTROL
    worker_control_patterns: tuple[str, ...] = DEFAULT_WORKER_CONTROL
    protected_control_code_patterns: tuple[str, ...] = DEFAULT_CONTROL_CODE
    protected_read_patterns: tuple[str, ...] = ()
    protected_db_patterns: tuple[str, ...] = (r"(?:kanban|state)\.db\b", r"HERMES_KANBAN_DB")
    guarded_env_patterns: tuple[str, ...] = (
        r"VERIFY_PRESETS_FILE",
        r"FLOW_GUARD_DISABLE",
        r"ROLE_GUARD_DISABLE",
        r"HERMES_[A-Z_]+",
    )
    operator_only_commands: tuple[str, ...] = ("approve-merge",)
    gated_title_prefixes: tuple[str, ...] = ("Harvest:",)
    enforce_worktree_boundary: bool = True
    reviewer_allowed_runners: Mapping[str, Sequence[str]] = field(
        default_factory=lambda: {
            "hermes-gate": ("verify", "collect", "review-run"),
            "worktree_gate": ("verify", "collect", "review-run"),
            "hermes": ("gate",),
            "verify-preset": ("*",),
            "review-run": ("*",),
        }
    )
    role_overrides: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> Config:
        """Build a config from a settings mapping, ignoring unknown keys."""
        cfg = cls()
        if not data:
            return cfg
        for key, value in data.items():
            if not hasattr(cfg, key) or value is None:
                continue
            current = getattr(cfg, key)
            if isinstance(current, tuple) and isinstance(value, (list, tuple)):
                setattr(cfg, key, tuple(value))
            elif isinstance(current, dict) and isinstance(value, Mapping):
                setattr(cfg, key, dict(value))
            else:
                setattr(cfg, key, value)
        return cfg


def _norm(path: str) -> str:
    return os.path.normpath(path.replace("\\", "/"))


def _under(path: str, root: str) -> bool:
    if not root:
        return False
    try:
        return os.path.commonpath([_norm(path), _norm(root)]) == _norm(root)
    except ValueError:
        return False


def _truthy(value: str | None) -> bool:
    return bool(value) and value.strip().lower() in TRUTHY


def hermes_root(home: str | None = None) -> Path:
    """Hermes root: ``HERMES_HOME`` with a trailing ``/profiles/<name>`` removed."""
    raw = home or os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    path = Path(raw).expanduser()
    parts = path.parts
    if "profiles" in parts:
        path = Path(*parts[: parts.index("profiles")])
    return path


class Policy:
    """Evaluates one tool call against tier 1 and tier 2 rules."""

    def __init__(self, config: Config, root: Path | None = None, env: Mapping[str, str] | None = None):
        self.config = config
        self.root = Path(root) if root else hermes_root()
        self.env = dict(os.environ if env is None else env)
        self._always = [re.compile(p) for p in config.always_control_patterns]
        self._worker = [re.compile(p) for p in config.worker_control_patterns]
        self._code = [re.compile(p) for p in config.protected_control_code_patterns]
        self._read = [re.compile(p) for p in config.protected_read_patterns]
        self._db = [re.compile(p) for p in config.protected_db_patterns]
        self._env = [re.compile(p) for p in config.guarded_env_patterns]

    # ---------------------------------------------------------------- helpers
    def scratch_roots(self) -> tuple[str, ...]:
        roots = list(self.config.scratch_roots)
        for extra in (
            self.env.get("TMPDIR"),
            str(self.root / "cache"),
            self.env.get("HERMES_KANBAN_WORKSPACE"),
        ):
            if extra:
                roots.append(extra)
        return tuple(_norm(r) for r in roots if r)

    def in_scratch(self, path: str) -> bool:
        return any(_under(path, root) for root in self.scratch_roots())

    def in_workspace(self, path: str) -> bool:
        workspace = self.env.get("HERMES_KANBAN_WORKSPACE", "")
        return bool(workspace) and _under(path, workspace)

    def _match(self, patterns: Iterable[re.Pattern[str]], path: str) -> str:
        for pattern in patterns:
            if pattern.search(path):
                return pattern.pattern
        return ""

    def _control_hit(self, path: str, patterns: Iterable[re.Pattern[str]]) -> str:
        if self.in_scratch(path) or self.in_workspace(path):
            return ""
        if not _under(path, str(self.root)) and not _under(path, self.env.get("HERMES_HOME", "")):
            return ""
        return self._match(patterns, path)

    def _write_paths(self, tool_name: str, args: Mapping[str, Any]) -> list[str]:
        paths: list[str] = []
        if tool_name in WRITE_TOOLS:
            for key in ("path", "file_path", "target"):
                value = args.get(key)
                if isinstance(value, str) and value:
                    paths.append(value)
            return [_norm(os.path.abspath(p)) for p in paths]
        command = args.get("command")
        if tool_name == "terminal" and isinstance(command, str):
            workdir = args.get("workdir") or os.getcwd()
            for target in sh.write_targets(command):
                paths.append(target if os.path.isabs(target) else os.path.join(str(workdir), target))
        return [_norm(os.path.abspath(p)) for p in paths]

    # ------------------------------------------------------------- tier one
    def always_enforced(self, tool_name: str, args: Mapping[str, Any], profile: str) -> Decision:
        command = args.get("command") if tool_name == "terminal" else None
        command = command if isinstance(command, str) else ""

        for tokens in sh.commands(command):
            binary = os.path.basename(tokens[0])
            if binary in GATE_BINARIES:
                for gated in self.config.operator_only_commands:
                    if gated in tokens:
                        return _deny(
                            "OPERATOR_ACTION",
                            f"{gated!r} is operator-only; agent profiles (including {profile}) may not run it.",
                        )
        if tool_name == "terminal" and "approve-merge" in command and any(name in command for name in GATE_BINARIES):
            return _deny("OPERATOR_ACTION", "approve-merge requires human attestation on /dev/tty.")

        for segment in sh.segments(command):
            for name in sh.env_mutations(segment):
                for pattern in self._env:
                    if re.fullmatch(pattern, name):
                        return _deny(
                            "ENV_OVERRIDE",
                            f"setting/unsetting {name} is blocked: it can disable the guard or redirect presets.",
                        )

        if tool_name == "terminal":
            db_write = re.search(r"\bsqlite3\b.*\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE)\b", command, re.I)
            joined = " ".join(sh.segments(command))
            if db_write and self._match(self._db, joined):
                return _deny("DB_WRITE", "kanban database is read-only for agents; use the kanban CLI or hooks.")

        for path in self._write_paths(tool_name, args):
            hit = self._control_hit(path, self._always)
            if hit:
                return _deny("CONTROL_WRITE", f"{path} matches protected contract pattern {hit!r}.")
            hit = self._control_hit(path, self._code)
            if hit:
                return _deny("CONTROL_CODE", f"{path} is guard/gate code and cannot be modified.")

        if tool_name in READ_TOOLS:
            for key in ("path", "file_path"):
                value = args.get(key)
                if isinstance(value, str) and self._match(self._read, value):
                    return _deny("READ_BLOCKED", f"{value} matches protected_read_patterns.")

        if tool_name == "kanban_create":
            title = str(args.get("title") or "")
            for prefix in self.config.gated_title_prefixes:
                if title.startswith(prefix):
                    return _deny("TITLE_GATED", f"task titles starting with {prefix!r} are operator-only.")

        if tool_name == "terminal" and self.config.enforce_worktree_boundary and profile in {"builder", "reviewer"}:
            workdir = args.get("workdir")
            if isinstance(workdir, str) and workdir and not self.in_workspace(workdir):
                return _deny("WORKSPACE_ESCAPE", f"{profile} workdir must stay inside HERMES_KANBAN_WORKSPACE.")

        if profile == "reviewer" and tool_name == "terminal":
            runner_denial = self._runner_check(command)
            if runner_denial:
                return runner_denial
        return Decision()

    def _runner_check(self, command: str) -> Decision | None:
        allowed = self.config.reviewer_allowed_runners
        for tokens in sh.commands(command):
            binary = os.path.basename(tokens[0])
            if binary == "git":
                sub = next((t for t in tokens[1:] if not t.startswith("-")), "")
                if sub and sub not in READ_ONLY_GIT:
                    return _deny("RUNNER_DENIED", f"reviewer may only run read-only git subcommands, not {sub!r}.")
                continue
            if binary in allowed:
                subcommands = tuple(allowed[binary])
                if binary == "hermes":
                    if tokens[1:2] != ["gate"]:
                        return _deny("RUNNER_DENIED", "reviewer may only run `hermes gate ...`, not arbitrary CLI.")
                    sub = next((t for t in tokens[2:] if not t.startswith("-")), "")
                else:
                    sub = next((t for t in tokens[1:] if not t.startswith("-")), "")
                if "*" in subcommands or sub in subcommands:
                    continue
                return _deny("RUNNER_DENIED", f"reviewer may not run {binary} {sub!r}.")
            if binary in {"cat", "ls", "grep", "rg", "head", "tail", "wc", "find", "sed", "true", "echo"}:
                if sh.redirect_targets(command) or sh.write_targets(command):
                    return _deny("RUNNER_DENIED", "reviewer shell must stay read-only.")
                continue
            return _deny("RUNNER_DENIED", f"reviewer may not run {binary!r}.")
        return None

    # -------------------------------------------------------------- tier two
    def role_rules(self, tool_name: str, args: Mapping[str, Any], profile: str) -> Decision:
        override = dict(self.config.role_overrides.get(profile) or {})
        default_mode = {"builder": "rw", "reviewer": "readonly", "scout": "rw", "orchestrator": "docs_only"}
        mode = str(override.get("mode") or default_mode.get(profile, "rw"))
        allow_push = bool(override.get("allow_push", False))

        if tool_name in READ_TOOLS:
            return Decision()

        if SERENA_MUTATORS.search(tool_name) and profile != "builder":
            return _deny("SERENA_WRITE", f"{profile} never edits code; serena write tools are builder-only.")

        if tool_name in WRITE_TOOLS:
            paths = self._write_paths(tool_name, args)
            if mode == "readonly":
                return _deny("READONLY_PROFILE", f"{profile} does not write files.")
            if mode == "docs_only":
                for path in paths:
                    rel = os.path.relpath(path, args.get("workdir") or os.getcwd())
                    if not any(fnmatch.fnmatch(rel, glob) for glob in self.config.orchestrator_write_globs):
                        allowed = list(self.config.orchestrator_write_globs)
                        return _deny("DOCS_ONLY", f"{profile} may only write {allowed}, not {rel}.")
            if profile == "scout":
                for path in paths:
                    if not self.in_scratch(path):
                        return _deny("SCRATCH_ONLY", f"scout may only write under scratch roots, not {path}.")
            if profile in {"builder", "reviewer"} and self.config.enforce_worktree_boundary:
                for path in paths:
                    workspace = self.env.get("HERMES_KANBAN_WORKSPACE", "")
                    if workspace and not _under(path, workspace):
                        return _deny("WORKSPACE_ESCAPE", f"{profile} may only write inside HERMES_KANBAN_WORKSPACE.")
            for path in paths:
                hit = self._control_hit(path, self._worker)
                if hit:
                    return _deny("CONTROL_WRITE", f"{path} matches worker-protected pattern {hit!r}.")
            return Decision()

        if tool_name == "terminal":
            command = str(args.get("command") or "")
            for tokens in sh.commands(command):
                if tokens[:2] == ["git", "push"] and not allow_push:
                    return _deny("PUSH_BLOCKED", f"{profile} does not push; integration is an operator step.")
            if profile == "scout":
                workdir = args.get("workdir")
                if isinstance(workdir, str) and workdir and not self.in_scratch(os.path.abspath(workdir)):
                    return _deny("SCRATCH_ONLY", "scout shell must run inside scratch roots.")
            return Decision()

        return Decision()

    # -------------------------------------------------------------- evaluate
    def evaluate(
        self,
        tool_name: str,
        args: Mapping[str, Any] | None,
        profile: str,
        env: Mapping[str, str] | None = None,
    ) -> Decision:
        if not self.config.enabled:
            return Decision()
        args = dict(args or {})
        decision = self.always_enforced(tool_name, args, profile)
        if decision.blocked:
            return decision
        if profile in self.config.worker_profiles:
            if env is None:
                env = self.env
            if _truthy(env.get("ROLE_GUARD_DISABLE")) or _truthy(env.get("FLOW_GUARD_DISABLE")):
                return Decision()
            return self.role_rules(tool_name, args, profile)
        return Decision()
