"""Fixtures for the role-guard suite; data helpers live in ``roleguard_support``."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from roleguard_support import PLUGIN  # noqa: E402,F401  (re-exported for the hook tests)


@pytest.fixture()
def host(tmp_path):
    """Host whose workspace lives under the hermes root (the default test host)."""
    root = tmp_path / "hermes"
    ws = root / "kanban" / "workspaces" / "card-1"
    ws.mkdir(parents=True)
    (root / "plugins" / "role-guard").mkdir(parents=True)
    (root / "plugins" / "worktree-gate" / "worktree_gate").mkdir(parents=True)
    (root / "skills" / "s").mkdir(parents=True)
    (root / "kanban" / "boards" / "demo").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "schemas").mkdir()
    (tmp_path / "tmp").mkdir()
    env = {
        "HERMES_HOME": str(root),
        "HERMES_KANBAN_WORKSPACE": str(ws),
        "TMPDIR": str(tmp_path / "tmp"),
    }
    return root, ws, env


@pytest.fixture()
def profile_host(tmp_path):
    """Host whose ``HERMES_HOME`` is a profile home (``<root>/profiles/builder``).

    This is the layout of a real multi-profile host: control files live under
    ``<root>/profiles/<name>/`` as well as under ``<root>``.
    """
    root = tmp_path / "hermes"
    home = root / "profiles" / "builder"
    ws = home / "kanban" / "workspaces" / "card-1"
    ws.mkdir(parents=True)
    for rel in ("plugins/role-guard", "plugins/worktree-gate/worktree_gate", "bin", "schemas", "scripts"):
        (home / rel).mkdir(parents=True)
    (tmp_path / "tmp").mkdir()
    env = {
        "HERMES_HOME": str(home),
        "HERMES_KANBAN_WORKSPACE": str(ws),
        "TMPDIR": str(tmp_path / "tmp"),
    }
    return root, ws, env


@pytest.fixture()
def repo_host(tmp_path):
    """Host whose worktree is a normal repository checkout outside the hermes root."""
    root = tmp_path / "hermes"
    root.mkdir()
    repo = tmp_path / "repo"
    ws = repo / ".worktrees" / "t1"
    (ws / "worktree-gate" / "worktree_gate" / "schemas").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    (tmp_path / "tmp").mkdir()
    env = {
        "HERMES_HOME": str(root),
        "HERMES_KANBAN_WORKSPACE": str(ws),
        "TMPDIR": str(tmp_path / "tmp"),
    }
    return root, ws, env
