"""Receipt v2 shape, host-shared key semantics, cross-profile collect and review-run."""

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from worktree_gate import cli, evidence
from worktree_gate.errors import ContractError

HEAD = "a" * 40


def _key(tmp_path: Path, name: str = "receipt.key") -> bytes:
    return evidence.validate_key(evidence.keygen(tmp_path / name))


def _v2(
    key: bytes,
    *,
    board: str = "demo",
    task: str = "t1",
    preset: str = "unit",
    commit: str = HEAD,
    exit_code: int = 0,
) -> dict[str, Any]:
    return evidence.build_receipt(
        key=key,
        board=board,
        task=task,
        preset=preset,
        checks=(preset,),
        commit=commit,
        tree="b" * 40,
        manifest_digest="sha256:" + "c" * 64,
        exit_code=exit_code,
        timed_out=False,
        started=1.0,
        ended=2.0,
        runner="builder",
    )


def _publish(directory: Path, receipt: dict[str, Any], key: bytes) -> Path:
    return evidence.write_receipt(directory, receipt, evidence.sign(key, receipt))


def _write_raw(directory: Path, receipt: dict[str, Any], signature: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "raw--receipt.json"
    path.write_text(json.dumps({"receipt": receipt, "signature": signature}), encoding="utf-8")
    return path


def _home(tmp_path: Path) -> tuple[Path, Path, Path]:
    home, state, repo = tmp_path / "hermes", tmp_path / "state", tmp_path / "repo"
    repo.mkdir()
    return home, state, repo


def _board(home: Path, repo: Path, *, slug: str = "demo", presets: tuple[str, ...] = ("lint", "unit")) -> None:
    board_dir = home / "kanban" / "boards" / slug
    board_dir.mkdir(parents=True)
    (board_dir / "orchestration.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "board_slug": slug,
                "repo_root": str(repo),
                "base_ref": "refs/heads/main",
                "presets": {name: {"command": "true"} for name in presets},
            }
        ),
        encoding="utf-8",
    )


def _env(monkeypatch: pytest.MonkeyPatch, home: Path, state: Path) -> None:
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_GATE_STATE_DIR", str(state))
    for name in (
        "HERMES_EVIDENCE_DIR",
        "HERMES_GATE_EVIDENCE_KEY_FILE",
        "HERMES_REVIEW_EVIDENCE_KEY_FILE",
        "HERMES_PROFILE",
    ):
        monkeypatch.delenv(name, raising=False)


def test_v2_shape_is_five_keys_and_the_hmac_covers_all_of_them(tmp_path):
    key = _key(tmp_path)
    receipt = _v2(key)
    assert set(evidence.V2_KEYS) == {
        "predicateType",
        "builder",
        "externalParameters",
        "resolvedDependencies",
        "result",
    }
    assert set(receipt) == set(evidence.V2_KEYS)
    assert receipt["predicateType"] == evidence.PREDICATE_TYPE_V2
    assert receipt["builder"]["keyid"] == evidence.keyid(key)
    assert receipt["builder"]["id"] == "hermes-gate/builder"
    assert receipt["externalParameters"]["checks"] == ["unit"]
    assert receipt["resolvedDependencies"]["commit"] == HEAD

    signature = evidence.sign(key, receipt)
    assert evidence.verify(key, receipt, signature)
    assert evidence.check_receipt(receipt, signature, key) == 2

    mutations = {
        "builder": lambda payload: payload["builder"].update(id="hermes-gate/other"),
        "externalParameters": lambda payload: payload["externalParameters"].update(preset="other"),
        "resolvedDependencies": lambda payload: payload["resolvedDependencies"].update(commit="f" * 40),
        "result": lambda payload: payload["result"].update(exitCode=1),
    }
    for name, mutate in mutations.items():
        tampered = copy.deepcopy(receipt)
        mutate(tampered)
        assert not evidence.verify(key, tampered, signature), name
        with pytest.raises(ContractError) as exc:
            evidence.check_receipt(tampered, signature, key)
        assert exc.value.code == "RECEIPT_INVALID", name

    unknown = dict(copy.deepcopy(receipt), predicateType="https://example.invalid/receipt/v3")
    with pytest.raises(ContractError) as exc:
        evidence.check_receipt(unknown, evidence.sign(key, unknown), key)
    assert exc.value.code == "RECEIPT_INVALID"


def test_foreign_key_receipt_is_rejected_with_its_own_code(tmp_path):
    mine = _key(tmp_path, "mine.key")
    other = _key(tmp_path, "other.key")
    assert evidence.keyid(mine) != evidence.keyid(other)
    receipt = _v2(other)
    signature = evidence.sign(other, receipt)

    with pytest.raises(ContractError) as exc:
        evidence.check_receipt(receipt, signature, mine)
    assert exc.value.code == "EVIDENCE_FOREIGN_KEY"
    assert evidence.keyid(other) in exc.value.detail

    forged = copy.deepcopy(receipt)
    forged["builder"]["keyid"] = evidence.keyid(mine)
    with pytest.raises(ContractError) as exc:
        evidence.check_receipt(forged, signature, mine)
    assert exc.value.code == "RECEIPT_INVALID"


def test_v1_receipt_needs_the_documented_legacy_flag(tmp_path):
    key = _key(tmp_path)
    legacy = evidence.build_legacy_receipt(
        board="demo", task="t1", head=HEAD, preset="unit", exit_code=0, started=1.0, ended=2.0, runner="builder"
    )
    signature = evidence.sign(key, legacy)
    assert evidence.receipt_version(legacy) == 1

    with pytest.raises(ContractError) as exc:
        evidence.check_receipt(legacy, signature, key)
    assert exc.value.code == "EVIDENCE_LEGACY"
    assert "--allow-v1-receipt" in exc.value.detail
    assert evidence.check_receipt(legacy, signature, key, allow_legacy=True) == 1


def test_module_documents_the_v2_shape_and_the_legacy_flag(capsys):
    doc = evidence.__doc__ or ""
    for needle in ("predicateType", "builder", "externalParameters", "resolvedDependencies", "--allow-v1-receipt"):
        assert needle in doc, needle
    with pytest.raises(SystemExit):
        cli.main(["collect", "--help"])
    assert "--allow-v1-receipt" in capsys.readouterr().out


def test_collect_finds_receipts_under_two_profile_evidence_dirs(tmp_path, monkeypatch, capsys):
    home, state, _ = _home(tmp_path)
    key_path = evidence.keygen(state / "receipt.key")
    key = evidence.validate_key(key_path)
    dirs = [home / "profiles" / name / "evidence" for name in ("alpha", "beta")]
    for directory in dirs:
        _publish(directory, _v2(key), key)
    _env(monkeypatch, home, state)

    assert cli.main(["collect", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [Path(item["path"]).parent for item in report["verified"]] == dirs
    assert not (state / "receipts").exists(), "the verify-runner directory stays optional"


def test_collect_reports_tamper_and_foreign_key_apart(tmp_path, monkeypatch, capsys):
    home, state, _ = _home(tmp_path)
    key = evidence.validate_key(evidence.keygen(state / "receipt.key"))
    other = _key(tmp_path, "other.key")
    directory = home / "profiles" / "alpha" / "evidence"
    good = _publish(directory, _v2(key), key)
    tampered_path = _publish(directory, _v2(key, preset="lint"), key)
    tampered = json.loads(tampered_path.read_text(encoding="utf-8"))
    tampered["receipt"]["result"]["exitCode"] = 1
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    _publish(directory, _v2(other, preset="extra"), other)
    _env(monkeypatch, home, state)

    assert cli.main(["collect", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert [item["path"] for item in report["verified"]] == [str(good)]
    codes = {Path(item["path"]).name: item["code"] for item in report["rejected"]}
    assert codes[tampered_path.name] == "RECEIPT_INVALID"
    assert sorted(codes.values()) == ["EVIDENCE_FOREIGN_KEY", "RECEIPT_INVALID"]


def test_collect_rejects_a_v1_receipt_without_the_legacy_flag(tmp_path, monkeypatch, capsys):
    home, state, _ = _home(tmp_path)
    key = evidence.validate_key(evidence.keygen(state / "receipt.key"))
    legacy = evidence.build_legacy_receipt(
        board="demo", task="t1", head=HEAD, preset="unit", exit_code=0, started=1.0, ended=2.0, runner="builder"
    )
    directory = home / "profiles" / "alpha" / "evidence"
    _write_raw(directory, legacy, evidence.sign(key, legacy))
    _env(monkeypatch, home, state)

    assert cli.main(["collect", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert [item["code"] for item in report["rejected"]] == ["EVIDENCE_LEGACY"]
    assert report["verified"] == []

    assert cli.main(["collect", "--json", "--allow-v1-receipt"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [item["preset"] for item in report["verified"]] == ["unit"]
    assert report["rejected"] == []


def test_review_run_is_ready_when_every_preset_has_a_passing_receipt(tmp_path, monkeypatch, capsys):
    home, state, repo = _home(tmp_path)
    _board(home, repo)
    key = evidence.validate_key(evidence.keygen(state / "receipt.key"))
    directory = home / "profiles" / "alpha" / "evidence"
    paths = [_publish(directory, _v2(key, preset=name), key) for name in ("lint", "unit")]
    _env(monkeypatch, home, state)

    assert cli.main(["review-run", "--board", "demo", "--task", "t1", "--head", HEAD, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["decision"] == "ready"
    assert report["receipts"] == [str(path) for path in paths]
    assert {item["status"] for item in report["presets"]} == {"verified"}

    assert cli.main(["review-run", "--board", "demo", "--task", "t1", "--head", HEAD]) == 0
    human = capsys.readouterr().out
    assert "decision ready" in human
    assert str(paths[0]) in human


def test_review_run_blocks_and_names_the_missing_preset(tmp_path, monkeypatch, capsys):
    home, state, repo = _home(tmp_path)
    _board(home, repo)
    key = evidence.validate_key(evidence.keygen(state / "receipt.key"))
    _publish(home / "profiles" / "alpha" / "evidence", _v2(key, preset="unit"), key)
    _env(monkeypatch, home, state)

    assert cli.main(["review-run", "--board", "demo", "--task", "t1", "--head", HEAD, "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["decision"] == "blocked"
    statuses = {item["preset"]: item["status"] for item in report["presets"]}
    assert statuses == {"lint": "missing", "unit": "verified"}


def test_review_run_blocks_on_a_tampered_receipt(tmp_path, monkeypatch, capsys):
    home, state, repo = _home(tmp_path)
    _board(home, repo, presets=("unit",))
    key = evidence.validate_key(evidence.keygen(state / "receipt.key"))
    directory = home / "profiles" / "alpha" / "evidence"
    path = _publish(directory, _v2(key), key)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["receipt"]["result"]["exitCode"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")
    _env(monkeypatch, home, state)

    assert cli.main(["review-run", "--board", "demo", "--task", "t1", "--head", HEAD, "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["decision"] == "blocked"
    assert [item["code"] for item in report["rejected"]] == ["RECEIPT_INVALID"]
    assert report["presets"][0]["status"] == "missing"


def test_verify_then_collect_then_review_run_agree_on_one_receipt(tmp_path, monkeypatch, capsys):
    home, state, repo = _home(tmp_path)
    _board(home, repo, presets=("unit",))
    key = evidence.validate_key(evidence.keygen(state / "receipt.key"))
    _env(monkeypatch, home, state)
    head = cli._git_field(repo, "HEAD")
    assert head == ""

    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "main.txt").write_text("main\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "main.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=gate", "-c", "user.email=gate@example.invalid", "commit", "-qm", "c"],
        check=True,
    )
    head = cli._git_field(repo, "HEAD")
    assert len(head) == 40

    assert (
        cli.main(["verify", "unit", "--board", "demo", "--task", "t1", "--repo", str(repo), "--profile", "worker"]) == 0
    )
    summary = json.loads(capsys.readouterr().out)
    stored, signature = evidence.read_receipt(Path(summary["receipt"]))
    assert evidence.check_receipt(stored, signature, key) == 2
    assert stored["resolvedDependencies"]["commit"] == head
    assert stored["builder"]["id"] == "hermes-gate/worker"

    assert cli.main(["collect", "--json", "--board", "demo", "--task", "t1", "--head", head]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [item["path"] for item in report["verified"]] == [summary["receipt"]]

    assert cli.main(["review-run", "--board", "demo", "--task", "t1", "--repo", str(repo), "--json"]) == 0
    decision = json.loads(capsys.readouterr().out)
    assert decision["decision"] == "ready"
    assert decision["receipts"] == [summary["receipt"]]
    assert decision["commit"] == head


def test_review_run_requires_a_profile_before_it_records_a_builder_id(tmp_path, monkeypatch, capsys):
    home, state, repo = _home(tmp_path)
    _board(home, repo)
    evidence.keygen(state / "receipt.key")
    _env(monkeypatch, home, state)

    assert cli.main(["verify", "unit", "--board", "demo", "--task", "t1", "--repo", str(repo)]) == 2
    assert "PROFILE_REQUIRED" in capsys.readouterr().err
