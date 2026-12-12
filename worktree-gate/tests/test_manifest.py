import json

import pytest
from worktree_gate import manifest
from worktree_gate.errors import ContractError


def write(tmp_path, data):
    path = tmp_path / "orchestration.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def base(**extra):
    data = {
        "schema_version": 2,
        "board_slug": "demo",
        "repo_root": "/tmp/demo-repo",
        "base_ref": "refs/heads/dev",
        "presets": {"unit": {"command": "pytest -q"}},
    }
    data.update(extra)
    return data


def test_defaults_are_materialized(tmp_path):
    loaded = manifest.load_manifest(write(tmp_path, base()))
    assert loaded.worktree_dir == ".worktrees"
    assert loaded.branch_prefix == "wt/"
    assert loaded.presets["unit"].lock_free is False
    assert loaded.presets["unit"].source == "host"
    assert loaded.overlay_used is False


def test_schema_v1_still_loads(tmp_path):
    data = base()
    data["schema_version"] = 1
    data["presets"]["unit"]["env_by_profile"] = {
        "orchestrator": [],
        "builder": [],
        "reviewer": [],
        "scout": [],
    }
    loaded = manifest.load_manifest(write(tmp_path, data))
    assert loaded.schema_version == 2
    assert set(loaded.presets["unit"].env_by_profile) == {"orchestrator", "builder", "reviewer", "scout"}


def test_overlay_adds_preset(tmp_path):
    loaded = manifest.load_manifest(write(tmp_path, base()), overlay={"presets": {"lint": {"command": "ruff check ."}}})
    assert loaded.presets["lint"].source == "overlay"
    assert loaded.overlay_used is True


def test_overlay_name_conflict_fails_closed(tmp_path):
    with pytest.raises(ContractError) as exc:
        manifest.load_manifest(write(tmp_path, base()), overlay={"presets": {"unit": {"command": "false"}}})
    assert exc.value.code == "PRESET_CONFLICT"


@pytest.mark.parametrize(
    "forbidden",
    [
        {"command": "x", "env_by_profile": {"builder": ["GH_TOKEN"]}},
        {"command": "x", "cleanup_hooks": ["rm -rf /"]},
        {"command": "x", "lock_free": True},
    ],
)
def test_overlay_cannot_escalate(tmp_path, forbidden):
    with pytest.raises(ContractError) as exc:
        manifest.load_manifest(write(tmp_path, base()), overlay={"presets": {"extra": forbidden}})
    assert exc.value.code == "OVERLAY_FORBIDDEN"


def test_path_traversal_rejected(tmp_path):
    with pytest.raises(ContractError) as exc:
        manifest.load_manifest(write(tmp_path, base(worktree_dir="../outside")))
    assert exc.value.code == "MANIFEST_INVALID"


def test_empty_host_manifest_rejected(tmp_path):
    with pytest.raises(ContractError) as exc:
        manifest.load_manifest(write(tmp_path, base(presets={})))
    assert exc.value.code == "MANIFEST_INVALID"


def test_unsupported_version_rejected(tmp_path):
    with pytest.raises(ContractError) as exc:
        manifest.load_manifest(write(tmp_path, base(schema_version=3)))
    assert exc.value.code == "MANIFEST_UNSUPPORTED_VERSION"


def test_timeout_bounds(tmp_path):
    with pytest.raises(ContractError):
        manifest.load_manifest(write(tmp_path, base(presets={"u": {"command": "x", "timeout_seconds": 5}})))
