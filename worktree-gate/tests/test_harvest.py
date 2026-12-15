"""``harvest-check`` judges the operator-approved merge by git ancestry.

The commit under judgement comes from the merge attestation ``approve-merge``
produced, never from the Harvest card's ``branch_name``: a card field is a claim
someone can edit, ``git merge-base --is-ancestor`` is an observation. A missing
or unreadable attestation is its own refusal (exit 4), so a broken setup can
never read as a successful harvest.
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from worktree_gate import cli, evidence, harvest
from worktree_gate.errors import ContractError

BOARD = "demo"
TASK = "t1"


# --------------------------------------------------------------------------- fixtures


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def _repo(tmp_path: Path, name: str = "repo") -> Path:
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "main.txt").write_text("main\n", encoding="utf-8")
    _git(repo, "add", "main.txt")
    _git(repo, "-c", "user.name=gate", "-c", "user.email=gate@example.invalid", "commit", "-qm", "c")
    return repo


def _commit(repo: Path, name: str, body: str = "x\n") -> str:
    (repo / name).write_text(body, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "-c", "user.name=gate", "-c", "user.email=gate@example.invalid", "commit", "-qm", f"add {name}")
    return _git(repo, "rev-parse", "HEAD")


def _unmerged(repo: Path, branch: str = f"wt/{TASK}") -> str:
    """A commit that exists but is not reachable from the target ref."""
    _git(repo, "checkout", "-q", "-b", branch, "main")
    try:
        return _commit(repo, "side.txt", "side\n")
    finally:
        _git(repo, "checkout", "-q", "main")


def _board(home: Path, repo: Path, *, base_ref: str = "refs/heads/main") -> Path:
    board_dir = home / "kanban" / "boards" / BOARD
    board_dir.mkdir(parents=True, exist_ok=True)
    path = board_dir / "orchestration.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "board_slug": BOARD,
                "repo_root": str(repo),
                "base_ref": base_ref,
                "worktree_dir": ".worktrees",
                "branch_prefix": "wt/",
                "presets": {"unit": {"command": "true"}},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _env(monkeypatch: Any, home: Path, state: Path) -> None:
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_GATE_STATE_DIR", str(state))
    for name in ("HERMES_EVIDENCE_DIR", "HERMES_PROFILE", "HERMES_KANBAN_TASK", "HERMES_KANBAN_BOARD"):
        monkeypatch.delenv(name, raising=False)


def _attestation_path(state: Path, board: str = BOARD, task: str = TASK) -> Path:
    return state / "attestations" / board / f"{task}.json"


def _record(head: str, *, board: str = BOARD, task: str = TASK, **overrides: Any) -> dict[str, Any]:
    """The exact record shape ``approve-merge`` prints for a human approval."""
    record: dict[str, Any] = {
        "attestation": "approve-merge",
        "recorded_by": "human-operator",
        "board": board,
        "task": task,
        "branch": f"wt/{task}",
        "head": head,
        "receipt": "/state/receipts/review.json",
        "keyid": "sha256:" + "a" * 64,
        "nonce_sha256": "b" * 64,
        "tty": "/dev/tty",
        "attested_at": 1797183314.5,
    }
    record.update(overrides)
    return record


def _write_attestation(path: Path, head: str, **overrides: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_record(head, **overrides), sort_keys=True), encoding="utf-8")
    return path


def _snapshot(repo: Path) -> tuple[str, str, str]:
    """Everything a harvest must leave alone: dirt, every branch, the current HEAD."""
    return (
        _git(repo, "status", "--porcelain"),
        _git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"),
        _git(repo, "rev-parse", "HEAD"),
    )


def _run(args: list[str]) -> int:
    return cli.main(["harvest-check", *args])


def _base(repo: Path) -> list[str]:
    return [TASK, "--board", BOARD, "--repo", str(repo)]


# ----------------------------------------------------------------- cycle A: the verdict


def test_merged_sha_that_is_an_ancestor_is_harvested(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _commit(repo, "merged.txt", "merged\n")
    _write_attestation(_attestation_path(state), merged)

    assert _run(_base(repo)) == 0
    out = capsys.readouterr().out
    assert "harvested" in out
    assert "refs/heads/main" in out
    assert merged in out


def test_json_reports_the_ref_the_sha_and_the_verdict(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    attestation = _write_attestation(_attestation_path(state), merged)

    assert _run([*_base(repo), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["outcome"] == "harvested"
    assert payload["ref"] == "refs/heads/main"
    assert payload["ref_sha"] == _git(repo, "rev-parse", "refs/heads/main")
    assert payload["head"] == merged
    assert payload["task"] == TASK
    assert payload["board"] == BOARD
    assert payload["attestation"] == str(attestation)


def test_sha_outside_the_target_ref_is_refused_and_names_both_sides(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    unmerged = _unmerged(repo)
    _write_attestation(_attestation_path(state), unmerged)
    before = _snapshot(repo)

    assert _run(_base(repo)) == 3
    err = capsys.readouterr().err
    assert "HARVEST_NOT_ANCESTOR" in err
    assert unmerged in err
    assert "refs/heads/main" in err
    assert _snapshot(repo) == before


# ------------------------------------------------- cycle B: the attestation is required


def test_missing_attestation_is_a_distinct_refusal_and_changes_nothing(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    before = _snapshot(repo)
    expected = _attestation_path(state)

    assert _run(_base(repo)) == 4
    err = capsys.readouterr().err
    assert "ATTESTATION_MISSING" in err
    assert str(expected) in err
    assert "NOT_IMPLEMENTED" not in err
    assert _snapshot(repo) == before
    assert not (state / "harvest.log").exists()


def test_unreadable_attestation_is_refused_as_missing(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    path = _attestation_path(state)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    assert _run(_base(repo)) == 4
    assert "ATTESTATION_MISSING" in capsys.readouterr().err


def test_captured_attestation_path_is_accepted(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    captured = _write_attestation(tmp_path / "captured" / "t1.json", merged)

    assert _run([*_base(repo), "--attestation", str(captured)]) == 0
    assert merged in capsys.readouterr().out


# ------------------------------------------------ cycle C: the record must be about us


def test_attestation_for_another_task_is_a_contract_error(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    _write_attestation(_attestation_path(state), merged, task="t2")

    assert _run(_base(repo)) == 2
    err = capsys.readouterr().err
    assert "ATTESTATION_INVALID" in err
    assert "t2" in err


def test_attestation_for_another_board_is_a_contract_error(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    _write_attestation(_attestation_path(state), merged, board="other")

    assert _run(_base(repo)) == 2
    assert "ATTESTATION_INVALID" in capsys.readouterr().err


def test_attestation_that_is_not_an_operator_record_is_refused(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    _write_attestation(_attestation_path(state), merged, recorded_by="builder")

    assert _run(_base(repo)) == 2
    err = capsys.readouterr().err
    assert "ATTESTATION_INVALID" in err
    assert "builder" in err


def test_attestation_naming_an_unknown_commit_is_a_contract_error(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    _write_attestation(_attestation_path(state), "dead" * 10)

    assert _run(_base(repo)) == 2
    err = capsys.readouterr().err
    assert "ATTESTATION_INVALID" in err
    assert "dead" * 10 in err


# --------------------------------------- cycle D: the card's branch name decides nothing


def test_a_merged_branch_name_cannot_harvest_an_unmerged_commit(tmp_path, monkeypatch, capsys):
    """``wt/t1`` is fully merged, but the attested SHA is not: the SHA wins, exit 3."""
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    unmerged = _unmerged(repo)
    _git(repo, "branch", "-f", "wt/t1", "main")  # the card's branch is at the target ref
    _write_attestation(_attestation_path(state), unmerged)

    assert _run(_base(repo)) == 3
    assert "HARVEST_NOT_ANCESTOR" in capsys.readouterr().err


def test_an_unmerged_branch_name_cannot_hold_back_a_merged_commit(tmp_path, monkeypatch, capsys):
    """``wt/t1`` carries an unmerged commit, but the attested SHA is merged: exit 0."""
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    _unmerged(repo)
    merged = _commit(repo, "merged.txt", "merged\n")
    _write_attestation(_attestation_path(state), merged)

    assert _run(_base(repo)) == 0
    assert "harvested" in capsys.readouterr().out


# ---------------------------------------------------- cycle E: one log line, no mutation


def test_a_judged_harvest_writes_one_log_line_under_state_dir(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    _write_attestation(_attestation_path(state), merged)
    before = _snapshot(repo)

    assert _run(_base(repo)) == 0
    lines = (state / "harvest.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["outcome"] == "harvested"
    assert entry["board"] == BOARD
    assert entry["task"] == TASK
    assert entry["head"] == merged
    assert entry["ref"] == "refs/heads/main"
    assert _snapshot(repo) == before


def test_a_refused_harvest_also_keeps_the_repository_untouched(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    unmerged = _unmerged(repo)
    _write_attestation(_attestation_path(state), unmerged)
    before = _snapshot(repo)

    assert _run(_base(repo)) == 3
    capsys.readouterr()
    assert _snapshot(repo) == before
    entry = json.loads((state / "harvest.log").read_text(encoding="utf-8").splitlines()[0])
    assert entry["outcome"] == "not-ancestor"
    assert entry["head"] == unmerged


# ------------------------------------ cycle F: the target ref comes from the manifest


def test_a_board_without_a_manifest_is_refused_instead_of_judging_HEAD(tmp_path, monkeypatch, capsys):
    """No ``orchestration.json`` means no configured target ref: exit 2, never ``HEAD``.

    The attested SHA is the repository's own HEAD here, so a silent ``base_ref="HEAD"``
    fallback would print "harvested" and exit 0 for a merge that never reached a target ref.
    """
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _env(monkeypatch, home, state)  # deliberately no _board(): no orchestration.json
    merged = _git(repo, "rev-parse", "HEAD")
    _write_attestation(_attestation_path(state), merged)
    before = _snapshot(repo)

    assert _run(_base(repo)) == 2
    err = capsys.readouterr().err
    assert "MANIFEST_MISSING" in err
    assert "orchestration.json" in err
    assert "harvested" not in err
    assert _snapshot(repo) == before
    assert not (state / "harvest.log").exists()


def test_a_board_from_the_environment_also_needs_a_manifest(tmp_path, monkeypatch, capsys):
    """``HERMES_KANBAN_BOARD`` supplies a name, not a target ref: still exit 2."""
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _env(monkeypatch, home, state)
    merged = _git(repo, "rev-parse", "HEAD")
    _write_attestation(_attestation_path(state), merged)
    before = _snapshot(repo)
    monkeypatch.setenv("HERMES_KANBAN_BOARD", BOARD)

    assert _run([TASK, "--repo", str(repo)]) == 2
    assert "MANIFEST_MISSING" in capsys.readouterr().err
    assert _snapshot(repo) == before
    assert not (state / "harvest.log").exists()


def test_the_manifest_ref_wins_when_the_worktree_head_is_elsewhere(tmp_path, monkeypatch, capsys):
    """Standing on the card branch is not evidence: the manifest ref is the only oracle."""
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)  # base_ref is refs/heads/main
    _env(monkeypatch, home, state)
    _git(repo, "checkout", "-q", "-b", f"wt/{TASK}", "main")
    head = _commit(repo, "side.txt", "side\n")  # HEAD now holds a commit main does not
    _write_attestation(_attestation_path(state), head)
    before = _snapshot(repo)

    assert _run(_base(repo)) == 3
    err = capsys.readouterr().err
    assert head in err
    assert "refs/heads/main" in err
    assert _snapshot(repo) == before


def test_approve_merge_populates_default_attestation_for_harvest_check(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    evidence.keygen(state / "receipt.key")
    _git(repo, "worktree", "add", "-q", "-b", f"wt/{TASK}", str(repo / ".worktrees" / TASK), "HEAD")
    work = repo / ".worktrees" / TASK
    head = _commit(work, "feat.txt", "feat\n")
    _env(monkeypatch, home, state)

    assert cli.main(["verify", "unit", "--board", BOARD, "--task", TASK, "--repo", str(work), "--profile", "w"]) == 0
    capsys.readouterr()
    assert (
        cli.main(["review-run", "--board", BOARD, "--task", TASK, "--head", head, "--repo", str(work), "--json"]) == 0
    )
    review_path = json.loads(capsys.readouterr().out)["review_receipt"]

    class FakeTty:
        def __init__(self) -> None:
            self.nonce = ""

        def write(self, text: str) -> None:
            match = re.search(r"nonce: ([0-9a-f]+)", text)
            if match:
                self.nonce = match.group(1)

        def read_line(self, timeout: float) -> str:
            return self.nonce

        def close(self) -> None:
            pass

    monkeypatch.setattr(cli, "open_attestation_tty", FakeTty)
    assert cli.main(["approve-merge", TASK, "--board", BOARD, "--repo", str(repo), "--receipt", review_path]) == 0
    out = capsys.readouterr().out
    assert str(_attestation_path(state)) in out
    assert _attestation_path(state).is_file()

    assert _run([TASK, "--board", BOARD]) == 3
    assert "HARVEST_NOT_ANCESTOR" in capsys.readouterr().err

    _git(
        repo,
        "-c",
        "user.name=gate",
        "-c",
        "user.email=gate@example.invalid",
        "merge",
        "--no-ff",
        "--no-edit",
        f"wt/{TASK}",
    )
    assert _run([TASK, "--board", BOARD, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["outcome"] == "harvested"
    assert payload["head"] == head


def test_verdict_judges_resolved_ref_sha_even_if_ref_moves_mid_check(tmp_path, monkeypatch, capsys):
    home, state = tmp_path / "hermes", tmp_path / "state"
    repo = _repo(tmp_path)
    _board(home, repo)
    _env(monkeypatch, home, state)
    old_sha = _git(repo, "rev-parse", "HEAD")
    side = _unmerged(repo)
    _write_attestation(_attestation_path(state), side)

    real_resolve_ref = harvest.resolve_ref

    def moving_resolve_ref(repo_root: Path, ref: str) -> str:
        resolved = real_resolve_ref(repo_root, ref)
        assert resolved == old_sha
        _git(repo_root, "update-ref", ref, side)
        return resolved

    monkeypatch.setattr(harvest, "resolve_ref", moving_resolve_ref)
    assert _run(_base(repo)) == 3
    err = capsys.readouterr().err
    assert old_sha in err
    entry = json.loads((state / "harvest.log").read_text(encoding="utf-8").splitlines()[0])
    assert entry["outcome"] == "not-ancestor"
    assert entry["ref_sha"] == old_sha


def test_default_attestation_path_rejects_traversal(tmp_path):
    with pytest.raises(ContractError) as board_exc:
        harvest.default_attestation_path(tmp_path, "../other", "t1")
    assert board_exc.value.code == "MANIFEST_INVALID"

    with pytest.raises(ContractError) as task_exc:
        harvest.default_attestation_path(tmp_path, "demo", "../t1")
    assert task_exc.value.code == "TASK_INVALID"
