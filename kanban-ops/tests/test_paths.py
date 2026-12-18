from pathlib import Path

import paths


def test_hermes_root_strips_only_trailing_profiles_segment():
    assert paths.hermes_root({"HERMES_HOME": "/srv/.hermes/profiles/builder"}) == Path("/srv/.hermes")
    assert paths.hermes_root({"HERMES_HOME": "/srv/.hermes/profiles/builder/"}) == Path("/srv/.hermes")
    assert paths.hermes_root({"HERMES_HOME": "/srv/profiles/alice/.hermes"}) == Path("/srv/profiles/alice/.hermes")
    assert paths.hermes_root({"HERMES_HOME": "/srv/.hermes/profiles"}) == Path("/srv/.hermes/profiles")


def test_board_and_state_paths_respect_ancestor_profiles_dir():
    env = {"HERMES_HOME": "/srv/profiles/alice/.hermes"}
    assert paths.board_db_path(env=env) == Path("/srv/profiles/alice/.hermes/kanban.db")
    assert paths.agents_dir(env=env) == Path("/srv/profiles/alice/.hermes/.agents")
    assert paths.state_dir(env=env) == Path("/srv/profiles/alice/.hermes/kanban-ops")
    assert paths.observer_state_path(env=env) == Path("/srv/profiles/alice/.hermes/kanban-ops/observed.json")


def test_board_db_path_prefers_board_scoped_db_and_keeps_explicit_overrides():
    env = {"HERMES_HOME": "/srv/.hermes", "HERMES_KANBAN_BOARD": "demo"}
    assert paths.board_db_path(env=env) == Path("/srv/.hermes/kanban/boards/demo/kanban.db")
    env_db = {**env, "HERMES_KANBAN_DB": "/tmp/kanban.db"}
    assert paths.board_db_path(env=env_db) == Path("/tmp/kanban.db")
    assert paths.board_db_path("/tmp/explicit.db", env=env_db) == Path("/tmp/explicit.db")
    assert paths.named_board_missing(env=env) is True
    assert paths.named_board_missing(env=env_db) is False
