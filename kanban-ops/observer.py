"""Read-only stall observer: one report per transition, and no repair path at all."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

try:
    from .board_stats import has_tasks_table, open_readonly
    from .paths import board_db_path, named_board_missing, observer_state_path
except ImportError:  # pragma: no cover
    from board_stats import has_tasks_table, open_readonly
    from paths import board_db_path, named_board_missing, observer_state_path

STALL_STATUSES = ("running",)
DEFAULT_STALL_SECONDS = 900
KIND_STALL = "stall"
STATE_VERSION = 1
NO_BOARD = "no board"


@dataclass(frozen=True)
class Observation:
    kind: str
    task_id: str
    status: str
    idle_seconds: int
    signature: str


@dataclass(frozen=True)
class ObserverRun:
    board: Path
    state_path: Path
    board_present: bool
    emitted: tuple[Observation, ...] = ()
    suppressed: tuple[str, ...] = ()
    cleared: tuple[str, ...] = ()
    state_written: bool = False
    error: str = ""


def signature(status: str, started_at: int | None, run_id: int | None) -> str:
    """Identity of one stall *transition*: a new run or restart makes a new signature."""
    start = "" if started_at is None else str(started_at)
    run = "" if run_id is None else str(run_id)
    return f"{status}|{start}|{run}"


def load_state(path: Path | str) -> dict[str, str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    stalls = data.get("stalls") if isinstance(data, dict) else None
    if not isinstance(stalls, dict):
        return {}
    return {str(task): value for task, value in stalls.items() if isinstance(value, str)}


def save_state(path: Path | str, stalls: dict[str, str]) -> bool:
    target = Path(path)
    payload = json.dumps({"version": STATE_VERSION, "stalls": dict(sorted(stalls.items()))}, indent=2) + "\n"
    if target.is_file() and target.read_text(encoding="utf-8") == payload:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
        delete=False,
    ) as handle:
        tmp_path = Path(handle.name)
        try:
            handle.write(payload)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
    try:
        tmp_path.replace(target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return True


def collect_stalls(conn, now: int, stall_seconds: int) -> tuple[Observation, ...]:
    marks = ", ".join("?" for _ in STALL_STATUSES)
    rows = conn.execute(
        "SELECT id, status, started_at, current_run_id, "
        "COALESCE(last_heartbeat_at, started_at, created_at, 0) AS last_seen "
        f"FROM tasks WHERE status IN ({marks}) ORDER BY id",
        STALL_STATUSES,
    )
    found = []
    for task_id, status, started_at, run_id, last_seen in rows:
        idle = max(0, int(now) - int(last_seen or 0))
        if idle < stall_seconds:
            continue
        found.append(
            Observation(
                kind=KIND_STALL,
                task_id=str(task_id),
                status=str(status),
                idle_seconds=idle,
                signature=signature(str(status), started_at, run_id),
            )
        )
    return tuple(found)


def observe(
    board: Path | str,
    state: Path | str,
    *,
    now: int | None = None,
    stall_seconds: int = DEFAULT_STALL_SECONDS,
) -> ObserverRun:
    board_path = Path(board).expanduser()
    state_path = Path(state).expanduser()
    clock = int(time.time() if now is None else now)
    previous = load_state(state_path)
    if not board_path.is_file():
        return ObserverRun(
            board=board_path, state_path=state_path, board_present=False, suppressed=tuple(sorted(previous))
        )
    has_tasks = False
    try:
        conn = open_readonly(board_path)
        try:
            if not has_tasks_table(conn):
                return ObserverRun(
                    board=board_path,
                    state_path=state_path,
                    board_present=False,
                    suppressed=tuple(sorted(previous)),
                )
            has_tasks = True
            observations = collect_stalls(conn, clock, stall_seconds)
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        kind = "schema mismatch" if has_tasks else "unreadable board"
        return ObserverRun(
            board=board_path,
            state_path=state_path,
            board_present=False,
            suppressed=tuple(sorted(previous)),
            error=f"{kind}: {board_path} ({exc})",
        )

    current = {observation.task_id: observation.signature for observation in observations}
    emitted = tuple(item for item in observations if previous.get(item.task_id) != item.signature)
    suppressed = tuple(sorted(item.task_id for item in observations if previous.get(item.task_id) == item.signature))
    cleared = tuple(sorted(set(previous) - set(current)))
    written = save_state(state_path, current) if current != previous else False
    return ObserverRun(
        board=board_path,
        state_path=state_path,
        board_present=True,
        emitted=emitted,
        suppressed=suppressed,
        cleared=cleared,
        state_written=written,
    )


def render(run: ObserverRun) -> str:
    if run.error:
        return run.error
    if not run.board_present:
        return f"{NO_BOARD}: {run.board} (nothing to observe)"
    lines = [
        f"board: {run.board}",
        f"stalls: {len(run.emitted)} new, {len(run.suppressed)} already reported",
    ]
    lines.extend(
        f"  {item.kind}: {item.task_id} status={item.status} idle={item.idle_seconds}s run={item.signature}"
        for item in run.emitted
    )
    if run.suppressed:
        lines.append(f"  (unchanged: {' '.join(run.suppressed)})")
    lines.append(f"cleared: {' '.join(run.cleared) if run.cleared else '(none)'}")
    return "\n".join(lines)


def report(
    db: str | None = None,
    state: str | None = None,
    *,
    now: int | None = None,
    stall_seconds: int = DEFAULT_STALL_SECONDS,
) -> tuple[str, int]:
    """A missing default board returns 0; a named missing board or bad schema returns 1."""
    try:
        path = board_db_path(db)
    except ValueError as exc:
        return f"error: {exc}", 1
    if named_board_missing(db):
        return f"error: board database missing: {path}", 1
    run = observe(path, observer_state_path(state), now=now, stall_seconds=stall_seconds)
    return render(run), (1 if run.error else 0)
