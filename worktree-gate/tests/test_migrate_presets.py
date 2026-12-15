"""``migrate-presets`` moves a v1 preset registry and v1 manifests forward.

v1 kept presets as ``name<TAB>command`` lines in ``<hermes_root>/bin/verify-presets.conf``
and as bare strings in the manifest. v2 wants objects in the manifest. The
conversion must be idempotent, must report every change, and must refuse rather
than pick a winner when the two sources disagree.
"""

import json
from pathlib import Path

import pytest
from worktree_gate import cli, manifest

REGISTRY = "bin/verify-presets.conf"


def _board(home: Path, repo: Path, *, presets: dict, schema_version: int = 2) -> Path:
    board_dir = home / "kanban" / "boards" / "demo"
    board_dir.mkdir(parents=True, exist_ok=True)
    path = board_dir / "orchestration.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": schema_version,
                "board_slug": "demo",
                "repo_root": str(repo),
                "base_ref": "refs/heads/main",
                "worktree_dir": ".worktrees",
                "branch_prefix": "wt/",
                "presets": presets,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _registry(home: Path, *lines: str) -> Path:
    path = home / REGISTRY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return path


def _env(monkeypatch: pytest.MonkeyPatch, home: Path, state: Path) -> None:
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_GATE_STATE_DIR", str(state))
    for name in ("HERMES_PROFILE", "HERMES_KANBAN_TASK", "HERMES_KANBAN_BOARD"):
        monkeypatch.delenv(name, raising=False)


def _run(args: list[str]) -> int:
    return cli.main(["migrate-presets", *args])


def test_migrate_presets_converts_v1_strings_and_the_registry_once(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    path = _board(home, repo, presets={"unit": "pytest -q"}, schema_version=1)
    registry = _registry(home, "# v1 registry", "", "lint\ttrue", "unit\tpytest -q")
    _env(monkeypatch, home, state)

    assert _run(["--board", "demo", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["written"] is True
    assert report["schema_version"] == {"from": 1, "to": 2}
    assert {(item["preset"], item["action"]) for item in report["changes"]} == {
        ("unit", "converted"),
        ("lint", "added"),
    }
    assert report["registry"] == str(registry)

    migrated = manifest.load_manifest(path)
    assert migrated.schema_version == 2
    assert sorted(migrated.presets) == ["lint", "unit"]
    assert migrated.presets["unit"].command == "pytest -q"
    assert migrated.presets["lint"].command == "true"

    settled = path.read_bytes()
    assert _run(["--board", "demo", "--json"]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["changes"] == []
    assert again["written"] is False
    assert path.read_bytes() == settled, "a second run must not rewrite the manifest"


def test_migrate_presets_refuses_a_conflicting_command_without_writing(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    path = _board(home, repo, presets={"unit": {"command": "true"}})
    registry = _registry(home, "unit\tpytest -q")
    before = path.read_bytes()
    _env(monkeypatch, home, state)

    assert _run(["--board", "demo", "--json"]) == 2
    err = capsys.readouterr().err
    assert "PRESET_CONFLICT" in err
    assert str(registry) in err and str(path) in err
    assert path.read_bytes() == before


def test_migrate_presets_refuses_a_duplicate_name_in_the_registry(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    path = _board(home, repo, presets={"unit": {"command": "true"}})
    registry = _registry(home, "lint\ttrue", "lint\tfalse")
    before = path.read_bytes()
    _env(monkeypatch, home, state)

    assert _run(["--board", "demo", "--json"]) == 2
    err = capsys.readouterr().err
    assert "PRESET_CONFLICT" in err
    assert str(registry) in err
    assert path.read_bytes() == before


def test_migrate_presets_dry_run_reports_without_writing(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    path = _board(home, repo, presets={"unit": "pytest -q"}, schema_version=1)
    _registry(home, "lint\ttrue")
    before = path.read_bytes()
    _env(monkeypatch, home, state)

    assert _run(["--board", "demo", "--dry-run", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["dry_run"] is True
    assert report["written"] is False
    assert len(report["changes"]) == 2
    assert path.read_bytes() == before


def test_migrate_presets_refuses_an_explicit_registry_that_does_not_exist(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    _board(home, repo, presets={"unit": {"command": "true"}})
    missing = tmp_path / "nope.conf"
    _env(monkeypatch, home, state)

    assert _run(["--board", "demo", "--from", str(missing)]) == 2
    err = capsys.readouterr().err
    assert "MANIFEST_MISSING" in err and str(missing) in err


def test_migrate_presets_refuses_unsupported_schema_version(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    path = _board(home, repo, presets={"unit": {"command": "true"}}, schema_version=3)
    before = path.read_bytes()
    _env(monkeypatch, home, state)

    assert _run(["--board", "demo"]) == 2
    assert "MANIFEST_UNSUPPORTED_VERSION" in capsys.readouterr().err
    assert path.read_bytes() == before
