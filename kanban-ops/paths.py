"""Host path resolution: the one place that knows where the board and state live."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

BOARD_DB_ENV = "HERMES_KANBAN_DB"
BOARD_ENV = "HERMES_KANBAN_BOARD"
BOARD_DB_NAME = "kanban.db"
BOARDS_SUBDIR = ("kanban", "boards")
STATE_DIR_NAME = "kanban-ops"
BOARD_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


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
    """``--db`` > ``HERMES_KANBAN_DB`` > ``kanban/boards/<board>/kanban.db`` > root ``kanban.db``."""
    source = os.environ if env is None else env
    chosen = str(explicit or "").strip() or (source.get(BOARD_DB_ENV) or "").strip()
    if chosen:
        return Path(chosen).expanduser()
    root = hermes_root(source)
    board = (source.get(BOARD_ENV) or "").strip()
    if board:
        if not BOARD_SLUG.match(board):
            raise ValueError(f"board slug {board!r} is not a valid board name")
        return root.joinpath(*BOARDS_SUBDIR, board, BOARD_DB_NAME)
    return root / BOARD_DB_NAME


def named_board_missing(explicit: str | None = None, env: Mapping[str, str] | None = None) -> bool:
    """True when a board was named by env and its board-scoped DB is absent."""
    source = os.environ if env is None else env
    if str(explicit or "").strip() or (source.get(BOARD_DB_ENV) or "").strip():
        return False
    if not (source.get(BOARD_ENV) or "").strip():
        return False
    try:
        return not board_db_path(explicit, source).is_file()
    except ValueError:
        return True


def agents_dir(env: Mapping[str, str] | None = None) -> Path:
    return hermes_root(env) / ".agents"


def state_dir(env: Mapping[str, str] | None = None) -> Path:
    return hermes_root(env) / STATE_DIR_NAME


def observer_state_path(explicit: str | None = None, env: Mapping[str, str] | None = None) -> Path:
    chosen = (explicit or "").strip()
    return Path(chosen).expanduser() if chosen else state_dir(env) / "observed.json"
