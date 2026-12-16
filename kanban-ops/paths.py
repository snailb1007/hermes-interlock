"""Host path resolution: the one place that knows where the board and state live."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

BOARD_DB_ENV = "HERMES_KANBAN_DB"
BOARD_DB_NAME = "kanban.db"
STATE_DIR_NAME = "kanban-ops"


def hermes_root(env: Mapping[str, str] | None = None) -> Path:
    """``HERMES_HOME`` with a trailing ``/profiles/<name>`` removed."""
    source = os.environ if env is None else env
    raw = source.get("HERMES_HOME") or str(Path.home() / ".hermes")
    path = Path(raw).expanduser()
    parts = path.parts
    if len(parts) >= 2 and parts[-2] == "profiles":
        # platform: only strip a trailing /profiles/<name>, not an ancestor named profiles
        path = path.parent.parent
    return path


def board_db_path(explicit: str | None = None, env: Mapping[str, str] | None = None) -> Path:
    """``--db`` > ``HERMES_KANBAN_DB`` > ``<hermes_root>/kanban.db``."""
    source = os.environ if env is None else env
    chosen = str(explicit or "").strip() or (source.get(BOARD_DB_ENV) or "").strip()
    if chosen:
        return Path(chosen).expanduser()
    return hermes_root(source) / BOARD_DB_NAME


def agents_dir(env: Mapping[str, str] | None = None) -> Path:
    return hermes_root(env) / ".agents"


def state_dir(env: Mapping[str, str] | None = None) -> Path:
    return hermes_root(env) / STATE_DIR_NAME


def observer_state_path(explicit: str | None = None, env: Mapping[str, str] | None = None) -> Path:
    chosen = (explicit or "").strip()
    return Path(chosen).expanduser() if chosen else state_dir(env) / "observed.json"
