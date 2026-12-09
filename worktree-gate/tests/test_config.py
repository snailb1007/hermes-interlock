from pathlib import Path

from worktree_gate import config


def test_state_dir_precedence(tmp_path):
    root = tmp_path / "hermes"
    assert config.resolve_state_dir({}, {}, root) == root / "worktree-gate"
    assert config.resolve_state_dir({}, {"state_dir": str(tmp_path / "shared")}, root) == tmp_path / "shared"
    assert config.resolve_state_dir({"HERMES_GATE_STATE_DIR": str(tmp_path / "env")},
                                    {"state_dir": str(tmp_path / "shared")}, root) == tmp_path / "env"


def test_state_dir_is_not_inside_worker_scratch(tmp_path):
    resolved = config.resolve_state_dir({}, {}, tmp_path / "hermes")
    assert "cache" not in resolved.parts


def test_hermes_root_strips_profile(tmp_path):
    home = tmp_path / "hermes" / "profiles" / "reviewer"
    assert config.hermes_root(str(home)) == (tmp_path / "hermes").resolve() or \
        config.hermes_root(str(home)) == tmp_path / "hermes"


def test_load_settings_reads_shared_and_legacy_key(tmp_path):
    root = tmp_path / "hermes"
    root.mkdir()
    (root / "worktree-gate.yaml").write_text(
        f"state_dir: {tmp_path / 'shared'}\ncmd_timeout_seconds: 120\n", encoding="utf-8"
    )
    settings = config.load_settings({"HERMES_REVIEW_EVIDENCE_KEY_FILE": "/tmp/k"}, root=root)
    assert settings.state_dir == tmp_path / "shared"
    assert settings.cmd_timeout_seconds == 120
    assert settings.evidence_key_file == "/tmp/k"
