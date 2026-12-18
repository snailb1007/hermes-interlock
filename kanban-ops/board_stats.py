"""Read-only board snapshot: totals, per-status and per-assignee counts."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

try:
    from .paths import board_db_path, named_board_missing
except ImportError:  # pragma: no cover
    from paths import board_db_path, named_board_missing

TERMINAL_STATUSES = ("archived", "cancelled", "done", "failed")
NO_BOARD = "no board"


def open_readonly(path: Path) -> sqlite3.Connection:
    """Open with ``mode=ro`` and ``query_only=ON``: a snapshot can never mutate the board."""
    # security: as_uri() percent-encodes #, ?, and % so SQLite cannot drop ?mode=ro
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
    except sqlite3.DatabaseError:
        conn.close()
        raise
    return conn


@dataclass(frozen=True)
class BoardSnapshot:
    path: Path
    present: bool
    total: int = 0
    open_tasks: int = 0
    counts_by_status: tuple[tuple[str, int], ...] = ()
    counts_by_assignee: tuple[tuple[str, int], ...] = ()
    open_ids: tuple[str, ...] = ()
    error: str = ""


def has_tasks_table(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'tasks'").fetchone()
    return row is not None


def _missing(path: Path) -> BoardSnapshot:
    return BoardSnapshot(path=path, present=False)


def collect(path: Path | str) -> BoardSnapshot:
    board = Path(path).expanduser()
    if not board.is_file():
        return _missing(board)
    has_tasks = False
    try:
        conn = open_readonly(board)
        try:
            if not has_tasks_table(conn):
                return _missing(board)
            has_tasks = True
            return _snapshot(conn, board)
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        kind = "schema mismatch" if has_tasks else "unreadable board"
        return BoardSnapshot(path=board, present=False, error=f"{kind}: {board} ({exc})")


def _snapshot(conn: sqlite3.Connection, board: Path) -> BoardSnapshot:
    marks = ", ".join("?" for _ in TERMINAL_STATUSES)
    total = int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
    counts_by_status = tuple(
        (str(row[0]), int(row[1]))
        for row in conn.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status ORDER BY status")
    )
    counts_by_assignee = tuple(
        (str(row[0]), int(row[1]))
        for row in conn.execute(
            "SELECT COALESCE(assignee, '-'), COUNT(*) FROM tasks GROUP BY COALESCE(assignee, '-') "
            "ORDER BY COALESCE(assignee, '-')"
        )
    )
    open_ids = tuple(
        str(row[0])
        for row in conn.execute(f"SELECT id FROM tasks WHERE status NOT IN ({marks}) ORDER BY id", TERMINAL_STATUSES)
    )
    return BoardSnapshot(
        path=board,
        present=True,
        total=total,
        open_tasks=len(open_ids),
        counts_by_status=counts_by_status,
        counts_by_assignee=counts_by_assignee,
        open_ids=open_ids,
    )


def _count_block(title: str, pairs: tuple[tuple[str, int], ...]) -> list[str]:
    if not pairs:
        return [f"by {title}: (none)"]
    return [f"by {title}:"] + [f"  {name}: {count}" for name, count in sorted(pairs)]


def render(snapshot: BoardSnapshot) -> str:
    if snapshot.error:
        return snapshot.error
    if not snapshot.present:
        return f"{NO_BOARD}: {snapshot.path} (nothing to report)"
    lines = [
        f"board: {snapshot.path}",
        f"tasks: {snapshot.total} total, {snapshot.open_tasks} open",
        *_count_block("status", snapshot.counts_by_status),
        *_count_block("assignee", snapshot.counts_by_assignee),
        f"open: {' '.join(snapshot.open_ids) if snapshot.open_ids else '(none)'}",
    ]
    return "\n".join(lines)


def report(db: str | None = None) -> tuple[str, int]:
    """A missing default board returns 0; a named missing board or bad schema returns 1."""
    try:
        path = board_db_path(db)
    except ValueError as exc:
        return f"error: {exc}", 1
    if named_board_missing(db):
        return f"error: board database missing: {path}", 1
    snapshot = collect(path)
    return render(snapshot), (1 if snapshot.error else 0)
