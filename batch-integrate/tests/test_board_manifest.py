"""The board manifest is read, validated and defaulted by this module alone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from batch_integrate import manifest
from batch_integrate.errors import ContractError
from support import make_repo, write_board


def test_missing_board_manifest_is_a_contract_error(tmp_path: Path) -> None:
    with pytest.raises(ContractError) as exc:
        manifest.load(tmp_path / "kanban" / "boards" / "demo" / "orchestration.json")
    assert exc.value.code == "MANIFEST_MISSING"


def test_manifest_requires_the_boards_presets_and_absolute_repo(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    path = write_board(tmp_path / "home", repo)
    raw = json.loads(path.read_text(encoding="utf-8"))

    for missing in ("schema_version", "board_slug", "repo_root", "base_ref", "presets"):
        broken = {key: value for key, value in raw.items() if key != missing}
        path.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ContractError) as exc:
            manifest.load(path)
        assert exc.value.code == "MANIFEST_INVALID"
        assert missing in exc.value.detail

    raw["presets"] = {}
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ContractError) as empty:
        manifest.load(path)
    assert empty.value.code == "MANIFEST_INVALID"

    relative = dict(raw, presets={"verify": {"command": "true"}}, repo_root="relative/path")
    path.write_text(json.dumps(relative), encoding="utf-8")
    with pytest.raises(ContractError) as absolute:
        manifest.load(path)
    assert absolute.value.code == "MANIFEST_INVALID"


def test_presets_keep_command_workdir_and_timeout(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    path = write_board(
        tmp_path / "home",
        repo,
        presets={"verify": {"command": "make check", "workdir": "pkg", "timeout_seconds": 60}},
    )

    board = manifest.load(path)

    preset = board.presets["verify"]
    assert (preset.name, preset.command, preset.workdir, preset.timeout_seconds) == ("verify", "make check", "pkg", 60)
    assert board.repo_root == repo.resolve()
    assert board.base_ref == "refs/heads/main"


def test_pr_metadata_block_is_read_from_the_integrate_section(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    path = write_board(
        tmp_path / "home",
        repo,
        pr_metadata={"base_ref": "refs/heads/dev", "labels": ["ai-bot", "ai"], "title_max_length": 72},
    )

    board = manifest.load(path)

    assert board.pr_metadata["base_ref"] == "refs/heads/dev"
    assert board.pr_metadata["labels"] == ["ai-bot", "ai"]
    assert board.pr_metadata["title_max_length"] == 72


def test_legacy_worktree_and_top_level_pr_metadata_fall_back_under_integrate(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    path = write_board(tmp_path / "home", repo)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["worktree"] = {"pr_metadata": {"base_ref": "refs/heads/legacy", "title_max_length": 80}}
    raw["pr_metadata"] = {"base_ref": "refs/heads/top"}
    raw["integrate"] = {"pr_metadata": {"base_ref": "refs/heads/dev"}}
    path.write_text(json.dumps(raw), encoding="utf-8")

    board = manifest.load(path)

    assert board.pr_metadata["base_ref"] == "refs/heads/dev"
    assert board.pr_metadata["title_max_length"] == 80


def test_booleans_are_rejected_for_schema_version_and_timeout_seconds(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    path = write_board(tmp_path / "home", repo)
    raw = json.loads(path.read_text(encoding="utf-8"))

    raw_bool_version = dict(raw, schema_version=True)
    path.write_text(json.dumps(raw_bool_version), encoding="utf-8")
    with pytest.raises(ContractError) as bad_version:
        manifest.load(path)
    assert bad_version.value.code == "MANIFEST_UNSUPPORTED_VERSION"

    raw_bool_timeout = dict(raw, presets={"verify": {"command": "true", "timeout_seconds": True}})
    path.write_text(json.dumps(raw_bool_timeout), encoding="utf-8")
    with pytest.raises(ContractError) as bad_timeout:
        manifest.load(path)
    assert bad_timeout.value.code == "MANIFEST_INVALID"
