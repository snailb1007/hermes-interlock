"""role-guard: two-tier ``pre_tool_call`` policy for multi-profile Hermes hosts.

Tier 1 protects the orchestration contract for every profile (including the
operator profile) and ignores the kill switch; tier 2 is the declarative
per-profile role policy and can be disabled with ``ROLE_GUARD_DISABLE``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

try:  # package import when loaded by the plugin loader
    from .policy import Config, Decision, Policy, hermes_root
except ImportError:  # pragma: no cover - plain-module import (tests)
    from policy import Config, Decision, Policy, hermes_root

PLUGIN_ID = "role-guard"
_SETTING_KEYS = (
    "enabled",
    "shared_config_path",
    "worker_profiles",
    "operator_profiles",
    "orchestrator_write_globs",
    "scratch_roots",
    "always_control_patterns",
    "worker_control_patterns",
    "protected_control_code_patterns",
    "protected_read_patterns",
    "protected_db_patterns",
    "guarded_env_patterns",
    "operator_only_commands",
    "gated_title_prefixes",
    "enforce_worktree_boundary",
    "reviewer_allowed_runners",
    "role_overrides",
)

_policy: Policy | None = None


def profile_name(env: Mapping[str, str] | None = None) -> str:
    source = os.environ if env is None else env
    return (source.get("HERMES_PROFILE") or "default").strip() or "default"


def _shared_path(ctx: Any, settings: Mapping[str, Any]) -> Path | None:
    configured = str(settings.get("shared_config_path") or "").strip()
    candidate = Path(configured).expanduser() if configured else hermes_root() / "role-guard.yaml"
    return candidate if candidate.is_file() else None


def load_shared(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        import yaml  # optional at import time
    except ImportError:  # pragma: no cover
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_settings(ctx: Any) -> dict[str, Any]:
    """Read this plugin's settings; the shared YAML is authoritative for security keys."""
    settings: dict[str, Any] = {}
    defaults = Config()
    for key in _SETTING_KEYS:
        try:
            value = ctx.get_config(key, getattr(defaults, key))
        except Exception:  # pragma: no cover - rejected config path
            continue
        if value is not None:
            settings[key] = value
    shared = load_shared(_shared_path(ctx, settings))
    for key in _SETTING_KEYS:
        if key in shared:
            settings[key] = shared[key]
    return settings


def build_policy(ctx: Any = None, env: Mapping[str, str] | None = None) -> Policy:
    settings = read_settings(ctx) if ctx is not None else {}
    return Policy(Config.from_mapping(settings), root=hermes_root(), env=env)


def _on_pre_tool_call(tool_name: str = "", args: Any = None, **_: Any) -> dict[str, str] | None:
    if _policy is None:  # pragma: no cover - register() always runs first
        return None
    decision: Decision = _policy.evaluate(
        tool_name, args if isinstance(args, dict) else {}, profile_name(), env=os.environ
    )
    if decision.allowed:
        return None
    return {"action": "block", "message": f"role-guard ({profile_name()}): [{decision.code}] {decision.reason}"}


def register(ctx: Any) -> None:
    global _policy
    _policy = build_policy(ctx)
    hook = getattr(ctx, "register_hook", None)
    if hook is None:  # pragma: no cover - host without hooks
        return
    hook("pre_tool_call", _on_pre_tool_call)
