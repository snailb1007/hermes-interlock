import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

spec = importlib.util.spec_from_file_location("kanban_ops_plugin", PLUGIN_DIR / "__init__.py")
module = importlib.util.module_from_spec(spec)
sys.modules["kanban_ops_plugin"] = module
spec.loader.exec_module(module)

TASKS_DDL = """
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT,
    assignee TEXT,
    status TEXT NOT NULL,
    priority INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    started_at INTEGER,
    completed_at INTEGER,
    last_heartbeat_at INTEGER,
    current_run_id INTEGER
)
"""

TASK_COLUMNS = (
    "id",
    "title",
    "assignee",
    "status",
    "created_at",
    "started_at",
    "completed_at",
    "last_heartbeat_at",
    "current_run_id",
)


def insert_task(conn: sqlite3.Connection, **fields) -> None:
    row = {"title": "", "assignee": None, "status": "todo", "created_at": 0}
    row.update(fields)
    columns = [c for c in TASK_COLUMNS if c in row]
    placeholders = ", ".join("?" for _ in columns)
    conn.execute(
        f"INSERT INTO tasks ({', '.join(columns)}) VALUES ({placeholders})",
        tuple(row[c] for c in columns),
    )


@pytest.fixture
def make_board(tmp_path):
    def _make(tasks=(), name="board.db"):
        path = tmp_path / name
        conn = sqlite3.connect(path)
        conn.execute(TASKS_DDL)
        for task in tasks:
            insert_task(conn, **task)
        conn.commit()
        conn.close()
        return path

    return _make


@pytest.fixture
def open_board():
    connections = []

    def _open(path):
        conn = sqlite3.connect(path)
        connections.append(conn)
        return conn

    yield _open
    for conn in connections:
        conn.close()
