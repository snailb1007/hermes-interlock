import pytest
from policy import Config, Policy


@pytest.fixture()
def host(tmp_path):
    root = tmp_path / "hermes"
    ws = root / "kanban" / "workspaces" / "card-1"
    ws.mkdir(parents=True)
    (root / "plugins" / "role-guard").mkdir(parents=True)
    (root / "skills" / "s").mkdir(parents=True)
    (root / "kanban" / "boards" / "demo").mkdir(parents=True)
    env = {
        "HERMES_HOME": str(root),
        "HERMES_KANBAN_WORKSPACE": str(ws),
        "TMPDIR": str(tmp_path / "tmp"),
    }
    (tmp_path / "tmp").mkdir()
    return root, ws, env


def make_policy(host, **overrides):
    root, ws, env = host
    # pytest's tmp_path lives under /tmp or /var/folders, which are real scratch
    # roots; pin the scratch list so control-pattern matching is what is tested.
    overrides.setdefault("scratch_roots", [str(env["TMPDIR"]), str(ws)])
    return Policy(Config.from_mapping(overrides), root=root, env=env)


def test_approve_merge_is_operator_only(host):
    pol = make_policy(host)
    decision = pol.evaluate("terminal", {"command": "hermes gate approve-merge --board demo --task t"}, "builder")
    assert decision.code == "OPERATOR_ACTION"


def test_env_override_blocked(host):
    pol = make_policy(host)
    decision = pol.evaluate("terminal", {"command": "FLOW_GUARD_DISABLE=1 git status"}, "builder")
    assert decision.code == "ENV_OVERRIDE"


def test_kill_switch_does_not_skip_tier_one(host):
    pol = make_policy(host)
    assert pol.evaluate(
        "terminal", {"command": "git push origin main"}, "builder", env={"ROLE_GUARD_DISABLE": "1"}
    ).allowed
    assert (
        pol.evaluate(
            "terminal", {"command": "hermes-gate approve-merge --task t"}, "builder", env={"ROLE_GUARD_DISABLE": "1"}
        ).code
        == "OPERATOR_ACTION"
    )


def test_contract_and_shared_config_are_protected(host):
    root, _, _ = host
    pol = make_policy(host)
    for name in ("kanban/boards/demo/orchestration.json", "role-guard.yaml", "worktree-gate.yaml"):
        decision = pol.evaluate("write_file", {"path": str(root / name)}, "builder")
        assert decision.code == "CONTROL_WRITE", name


def test_gate_code_is_protected(host):
    root, _, _ = host
    pol = make_policy(host)
    decision = pol.evaluate("write_file", {"path": str(root / "plugins" / "role-guard" / "policy.py")}, "builder")
    assert decision.code == "CONTROL_CODE"


def test_workspace_is_not_blocked_by_control_patterns(host):
    _, ws, _ = host
    pol = make_policy(host)
    assert pol.evaluate("write_file", {"path": str(ws / "src" / "app.py")}, "builder").allowed


def test_operator_profile_can_edit_hermes_tree(host):
    root, _, _ = host
    pol = make_policy(host)
    assert pol.evaluate("write_file", {"path": str(root / "skills" / "s" / "SKILL.md")}, "default").allowed
    manifest = str(root / "kanban/boards/demo/orchestration.json")
    assert pol.evaluate("write_file", {"path": manifest}, "default").code == "CONTROL_WRITE"


def test_orchestrator_is_docs_only(host, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pol = make_policy(host)
    assert pol.evaluate("write_file", {"path": ".planning/plan.md"}, "orchestrator").allowed
    assert pol.evaluate("write_file", {"path": "src/app.py"}, "orchestrator").code == "DOCS_ONLY"


def test_reviewer_is_read_only(host):
    pol = make_policy(host)
    assert pol.evaluate("write_file", {"path": "/tmp/x"}, "reviewer").code in {"READONLY_PROFILE", "SCRATCH_ONLY"}


def test_reviewer_runner_allowlist(host):
    pol = make_policy(host)
    assert pol.evaluate("terminal", {"command": "hermes-gate verify hygiene-unit"}, "reviewer").allowed
    assert pol.evaluate("terminal", {"command": "hermes-gate reclaim --apply"}, "reviewer").code == "RUNNER_DENIED"
    assert pol.evaluate("terminal", {"command": "git commit -m x"}, "reviewer").code == "RUNNER_DENIED"


def test_gated_title(host):
    pol = make_policy(host)
    assert pol.evaluate("kanban_create", {"title": "Harvest: merge cards"}, "orchestrator").code == "TITLE_GATED"


def test_protected_read_pattern(host):
    root, _, _ = host
    pol = make_policy(host, protected_read_patterns=[r"receipt\.key$"])
    assert pol.evaluate("read_file", {"path": str(root / "receipt.key")}, "builder").code == "READ_BLOCKED"
