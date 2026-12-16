import json
import sqlite3
from pathlib import Path

import observer
import pytest


@pytest.fixture
def stalled_board(make_board):
    return make_board(
        [
            {
                "id": "t_1",
                "title": "stuck",
                "status": "running",
                "created_at": 900,
                "started_at": 1000,
                "last_heartbeat_at": 1000,
                "current_run_id": 7,
            },
            {"id": "t_2", "title": "waiting", "status": "todo", "created_at": 950},
        ]
    )


def test_stall_reported_once_per_transition(stalled_board, tmp_path):
    state = tmp_path / "observed.json"
    first = observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    assert [o.task_id for o in first.emitted] == ["t_1"]
    assert first.suppressed == ()
    second = observer.observe(stalled_board, state, now=2100, stall_seconds=900)
    assert second.emitted == ()
    assert second.suppressed == ("t_1",)


def test_polling_does_not_grow_the_state_file(stalled_board, tmp_path):
    state = tmp_path / "observed.json"
    observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    before = state.read_bytes()
    for poll in range(3):
        run = observer.observe(stalled_board, state, now=2100 + poll, stall_seconds=900)
        assert run.emitted == ()
    assert state.read_bytes() == before


def test_new_run_transition_emits_again(stalled_board, tmp_path, open_board):
    state = tmp_path / "observed.json"
    observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    conn = open_board(stalled_board)
    conn.execute("UPDATE tasks SET current_run_id = 8, started_at = 2050, last_heartbeat_at = 2050 WHERE id = 't_1'")
    conn.commit()
    again = observer.observe(stalled_board, state, now=3100, stall_seconds=900)
    assert [o.task_id for o in again.emitted] == ["t_1"]


def test_fresh_heartbeat_is_not_a_stall(make_board, tmp_path):
    board = make_board(
        [
            {
                "id": "t_1",
                "title": "busy",
                "status": "running",
                "created_at": 1000,
                "started_at": 1000,
                "last_heartbeat_at": 1990,
                "current_run_id": 3,
            }
        ]
    )
    run = observer.observe(board, tmp_path / "observed.json", now=2000, stall_seconds=900)
    assert run.emitted == ()


def test_finished_card_drops_state_so_a_later_stall_is_new(stalled_board, tmp_path, open_board):
    state = tmp_path / "observed.json"
    observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    assert "t_1" in observer.load_state(state)

    conn = open_board(stalled_board)
    conn.execute("UPDATE tasks SET status = 'done', completed_at = 2200, last_heartbeat_at = 2200 WHERE id = 't_1'")
    conn.commit()
    observer.observe(stalled_board, state, now=2300, stall_seconds=900)
    assert observer.load_state(state) == {}

    conn.execute(
        "UPDATE tasks SET status = 'running', completed_at = NULL, started_at = 2400, "
        "last_heartbeat_at = 2400, current_run_id = 9 WHERE id = 't_1'"
    )
    conn.commit()
    again = observer.observe(stalled_board, state, now=4000, stall_seconds=900)
    assert [o.task_id for o in again.emitted] == ["t_1"]


def test_observer_leaves_the_board_untouched(stalled_board, tmp_path):
    state = tmp_path / "observed.json"
    before_bytes = stalled_board.read_bytes()
    before_mtime = stalled_board.stat().st_mtime_ns
    observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    observer.observe(stalled_board, state, now=2100, stall_seconds=900)
    assert stalled_board.read_bytes() == before_bytes
    assert stalled_board.stat().st_mtime_ns == before_mtime


def test_missing_board_is_reported_not_raised(tmp_path):
    run = observer.observe(tmp_path / "absent.db", tmp_path / "observed.json", now=2000)
    assert run.board_present is False
    assert run.emitted == ()
    assert "no board" in observer.render(run).lower()


def test_schema_mismatch_fails_closed_and_keeps_state(tmp_path):
    board = tmp_path / "old.db"
    conn = sqlite3.connect(board)
    conn.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, status TEXT NOT NULL, started_at INTEGER)")
    conn.execute("INSERT INTO tasks (id, status, started_at) VALUES ('t_1', 'running', 0)")
    conn.commit()
    conn.close()

    state = tmp_path / "observed.json"
    state.write_text(json.dumps({"version": 1, "stalls": {"t_prev": "running|1|1"}}), encoding="utf-8")

    run = observer.observe(board, state, now=2000, stall_seconds=900)
    assert run.board_present is False
    assert run.emitted == ()
    assert "schema mismatch" in run.error.lower()

    text, code = observer.report(str(board), str(state), now=2000, stall_seconds=900)
    assert code == 1
    assert "schema mismatch" in text.lower()
    assert "no board" not in text.lower()
    assert observer.load_state(state) == {"t_prev": "running|1|1"}


def test_corrupt_board_is_reported_not_raised(tmp_path):
    bad = tmp_path / "kanban.db"
    bad.write_text("not a database", encoding="utf-8")
    text, code = observer.report(str(bad), str(tmp_path / "observed.json"), now=2000, stall_seconds=900)
    assert code == 1
    assert "unreadable board" in text.lower()


def test_observe_handles_hash_in_board_path(tmp_path):
    odd = tmp_path / "a#b"
    odd.mkdir()
    board = odd / "kanban.db"
    conn = sqlite3.connect(board)
    conn.execute(
        "CREATE TABLE tasks (id TEXT PRIMARY KEY, status TEXT NOT NULL, started_at INTEGER, "
        "last_heartbeat_at INTEGER, created_at INTEGER, current_run_id INTEGER)"
    )
    conn.execute("INSERT INTO tasks VALUES ('t_1', 'running', 100, 100, 100, 1)")
    conn.commit()
    conn.close()

    text, code = observer.report(str(board), str(tmp_path / "observed.json"), now=2000, stall_seconds=900)
    assert code == 0
    assert "t_1" in text
    assert not (tmp_path / "a").exists()


def test_save_state_is_atomic_and_cleans_up_temp_files(tmp_path, monkeypatch):
    state = tmp_path / "observed.json"
    assert observer.save_state(state, {"t_1": "running|1|1"}) is True
    original = state.read_bytes()
    assert [p.name for p in tmp_path.iterdir()] == ["observed.json"]

    def fail_replace(self, target):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError):
        observer.save_state(state, {"t_2": "running|2|2"})

    assert state.read_bytes() == original
    assert [p.name for p in tmp_path.iterdir()] == ["observed.json"]


def test_corrupt_state_file_is_ignored(stalled_board, tmp_path):
    state = tmp_path / "observed.json"
    state.write_text("{not json", encoding="utf-8")
    run = observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    assert [o.task_id for o in run.emitted] == ["t_1"]
    assert json.loads(state.read_text(encoding="utf-8"))["version"] == 1


def test_render_names_each_new_observation(stalled_board, tmp_path):
    run = observer.observe(stalled_board, tmp_path / "observed.json", now=2000, stall_seconds=900)
    text = observer.render(run)
    assert "t_1" in text
    assert "stall" in text.lower()


def test_observe_state_dir_is_created_only_when_needed(stalled_board, tmp_path):
    nested = tmp_path / "state" / "deep" / "observed.json"
    observer.observe(stalled_board, nested, now=2000, stall_seconds=900)
    assert nested.is_file()


def test_records_survive_a_reload(stalled_board, tmp_path):
    state = tmp_path / "observed.json"
    observer.observe(stalled_board, state, now=2000, stall_seconds=900)
    assert observer.load_state(state) == {"t_1": "running|1000|7"}
    assert json.loads(state.read_text(encoding="utf-8")) == {"version": 1, "stalls": {"t_1": "running|1000|7"}}
