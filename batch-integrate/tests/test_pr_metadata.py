"""PR metadata is derived from commits plus verified receipts - nothing typed by hand."""

from __future__ import annotations

from pathlib import Path

from batch_integrate import config, pr_metadata, receipt_store
from batch_integrate import manifest as board_manifest
from support import git, make_branch, make_key, make_repo, write_board, write_receipt

SECTIONS = ("## Summary", "## Evidence", "## Merge Danger")


def _board_and_repo(tmp_path: Path) -> tuple[board_manifest.BoardManifest, Path]:
    repo = make_repo(tmp_path / "repo")
    make_branch(repo, "card/alpha", {"shared.txt": "alpha\n", "alpha.txt": "a\n"}, message="feat(alpha): add alpha")
    make_branch(repo, "card/beta", {"shared.txt": "beta\n", "beta.txt": "b\n"}, message="fix(beta): correct beta")
    path = write_board(
        tmp_path / "home",
        repo,
        presets={"verify": {"command": "true"}, "lint": {"command": "true"}},
        pr_metadata={"labels": ["ai-bot", "integrate"]},
    )
    return board_manifest.load(path), repo


def _head(repo: Path, branch: str = "card/alpha") -> str:
    return git(repo, "rev-parse", branch).stdout.strip()


def _settings(tmp_path: Path) -> config.Settings:
    return config.Settings(state_dir=tmp_path / "state", title_max_length=100)


def test_metadata_with_receipts_names_the_commit_the_presets_and_the_exit_code(tmp_path: Path) -> None:
    board, repo = _board_and_repo(tmp_path)
    head = _head(repo)
    key = make_key(tmp_path / "receipt.key")
    evidence = tmp_path / "evidence"
    write_receipt(evidence, key, commit=head, preset="verify")
    write_receipt(evidence, key, commit=head, preset="lint", checks=["lint", "fmt"])
    chain = receipt_store.for_commit(receipt_store.collect([evidence], key=key), head)

    meta = pr_metadata.build(
        board,
        head=head,
        branches=("card/alpha", "card/beta"),
        chain=chain,
        settings=_settings(tmp_path),
    )

    assert meta.fallback is False
    assert meta.commit == head
    assert meta.presets == ("lint", "verify")
    assert meta.receipts == (
        f"demo--t_card--{head[:12]}--lint.json",
        f"demo--t_card--{head[:12]}--verify.json",
    )
    for section in SECTIONS:
        assert section in meta.body
    assert head[:12] in meta.body
    assert "`verify`: exit 0" in meta.body
    assert "`lint`: exit 0" in meta.body
    assert "Fallback" not in meta.body
    assert meta.title.startswith(("feat(alpha):", "fix(beta):"))
    assert len(meta.title) <= 100
    assert meta.base_ref == "refs/heads/main"
    assert meta.labels == ("ai-bot", "integrate")


def test_a_body_without_receipts_is_labeled_as_the_fallback_path(tmp_path: Path) -> None:
    board, repo = _board_and_repo(tmp_path)
    head = _head(repo)

    meta = pr_metadata.build(
        board,
        head=head,
        branches=("card/alpha",),
        chain=(),
        settings=_settings(tmp_path),
    )

    assert meta.fallback is True
    assert meta.presets == ()
    assert meta.receipts == ()
    assert "Fallback (pre-receipt path)" in meta.body
    assert "no preset, command, or exit code is claimed" in meta.body
    for section in SECTIONS:
        assert section in meta.body


def test_receipts_for_another_commit_are_ignored(tmp_path: Path) -> None:
    board, repo = _board_and_repo(tmp_path)
    head = _head(repo)
    key = make_key(tmp_path / "receipt.key")
    evidence = tmp_path / "evidence"
    write_receipt(evidence, key, commit="9" * 40)
    collected = receipt_store.collect([evidence], key=key)

    meta = pr_metadata.build(
        board,
        head=head,
        branches=("card/alpha",),
        chain=collected,
        settings=_settings(tmp_path),
    )

    assert meta.fallback is True
    assert "Fallback (pre-receipt path)" in meta.body


def test_unverified_and_legacy_receipts_are_counted_not_trusted(tmp_path: Path) -> None:
    board, repo = _board_and_repo(tmp_path)
    head = _head(repo)
    key = make_key(tmp_path / "receipt.key")
    other = make_key(tmp_path / "other.key")
    evidence = tmp_path / "evidence"
    write_receipt(evidence, key, commit=head, preset="verify")
    write_receipt(evidence, other, commit=head, preset="lint")
    collected = receipt_store.collect([evidence], key=key)

    meta = pr_metadata.build(
        board,
        head=head,
        branches=("card/alpha",),
        chain=collected,
        settings=_settings(tmp_path),
    )

    assert meta.presets == ("verify",)
    assert meta.fallback is False
    assert "1 receipt was present but did not verify" in meta.body
    assert "EVIDENCE_FOREIGN_KEY" in meta.body


def test_the_merge_danger_section_names_shared_files_and_the_target(tmp_path: Path) -> None:
    board, repo = _board_and_repo(tmp_path)
    head = _head(repo)

    meta = pr_metadata.build(
        board,
        head=head,
        branches=("card/alpha", "card/beta"),
        chain=(),
        settings=_settings(tmp_path),
    )

    assert "Target: `refs/heads/main`" in meta.body
    assert "`card/alpha`" in meta.body and "`card/beta`" in meta.body
    assert "shared.txt" in meta.body


def test_title_is_truncated_to_the_configured_limit(tmp_path: Path) -> None:
    board, repo = _board_and_repo(tmp_path)
    head = _head(repo)

    title = pr_metadata.derive_title(board, head=head, limit=12)

    assert len(title) <= 12
    assert title.strip() == title
