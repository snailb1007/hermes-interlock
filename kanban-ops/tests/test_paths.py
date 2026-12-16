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
