"""pr-check lints the PR contract and the module manifests on the target branch."""

from __future__ import annotations

from pathlib import Path

from batch_integrate import pr_check
from support import git, make_branch, make_repo

SECTIONS = ("Summary", "Evidence", "Merge Danger")


def _module(name: str, version: str, requires: tuple[tuple[str, str], ...] = ()) -> str:
    lines = [f"name: {name}", f"version: {version}"]
    if requires:
        lines.append("requires_plugins:")
        for required, spec in requires:
            lines.append(f"  - id: {required}")
            lines.append(f'    version_range: "{spec}"')
    return "\n".join(lines) + "\n"


def _seed(repo: Path) -> None:
    files = {
        "role-guard/plugin.yaml": _module("role-guard", "0.1.0"),
        "worktree-gate/plugin.yaml": _module("worktree-gate", "0.2.0"),
        "batch-integrate/plugin.yaml": _module(
            "batch-integrate", "0.2.0", requires=(("worktree-gate", ">=0.2.0,<1.0"),)
        ),
    }
    for relative, body in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        git(repo, "add", relative)
    git(repo, "commit", "-qm", "chore: seed module manifests")


def _codes(violations: tuple[pr_check.Violation, ...]) -> list[str]:
    return [item.code for item in violations]


def test_title_lint_rejects_non_conventional_and_overlong_titles() -> None:
    assert _codes(pr_check.lint_title("Update the integration runner")) == ["TITLE_INVALID"]
    assert _codes(pr_check.lint_title("Feat(gate): capitalised type")) == ["TITLE_INVALID"]
    assert _codes(pr_check.lint_title("feat: " + "x" * 200, max_length=100)) == ["TITLE_INVALID"]
    assert pr_check.lint_title("feat(gate): add the integration runner") == ()
    assert pr_check.lint_title("fix(integrate)!: drop the legacy path") == ()
    assert pr_check.lint_title("chore: bump") == ()


def test_body_lint_requires_every_configured_h2_section() -> None:
    incomplete = "## Summary\n\n- one commit\n"

    violations = pr_check.lint_body(incomplete, required_sections=SECTIONS)

    assert _codes(violations) == ["BODY_MISSING_SECTION", "BODY_MISSING_SECTION"]
    assert "Evidence" in violations[0].detail
    assert "Merge Danger" in violations[1].detail
    assert pr_check.lint_body("## Summary\n## Evidence\n## Merge Danger\n", required_sections=SECTIONS) == ()


def test_title_and_body_lint_run_together(tmp_path: Path) -> None:
    violations = pr_check.check(
        title="Update the runner",
        body="## Summary\n\n- nothing\n",
        required_sections=SECTIONS,
        max_length=72,
    )

    assert _codes(violations).count("TITLE_INVALID") == 1
    assert _codes(violations).count("BODY_MISSING_SECTION") == 2


def test_manifest_lint_fails_on_a_stale_requirement_on_the_target_branch(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    _seed(repo)
    make_branch(
        repo,
        "card/stale",
        {"worktree-gate/plugin.yaml": _module("worktree-gate", "1.0.0")},
        message="feat(gate): ship 1.0",
    )
    head = git(repo, "rev-parse", "card/stale").stdout.strip()

    violations = pr_check.lint_manifests(repo, base_ref="refs/heads/main", head=head)

    assert _codes(violations) == ["MANIFEST_STALE"]
    assert "batch-integrate" in violations[0].detail
    assert "worktree-gate" in violations[0].detail
    assert "1.0.0" in violations[0].detail


def test_manifest_lint_fails_when_a_changed_module_did_not_bump_its_version(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    _seed(repo)
    make_branch(
        repo,
        "card/unbumped",
        {
            "role-guard/policy.py": "MODE = 'rw'\n",
            "worktree-gate/plugin.yaml": _module("worktree-gate", "0.3.0"),
        },
        message="feat(gate): worktree-gate 0.3.0",
    )
    head = git(repo, "rev-parse", "card/unbumped").stdout.strip()

    violations = pr_check.lint_manifests(repo, base_ref="refs/heads/main", head=head)

    assert _codes(violations) == ["MANIFEST_STALE"]
    assert "role-guard" in violations[0].detail
    assert "0.1.0" in violations[0].detail


def test_manifest_lint_accepts_a_consistent_bump(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    _seed(repo)
    make_branch(
        repo,
        "card/good",
        {
            "worktree-gate/plugin.yaml": _module("worktree-gate", "0.3.0"),
            "worktree-gate/gate.py": "OK = True\n",
        },
        message="feat(gate): worktree-gate 0.3.0",
    )
    head = git(repo, "rev-parse", "card/good").stdout.strip()

    violations = pr_check.lint_manifests(repo, base_ref="refs/heads/main", head=head)

    assert violations == ()


def test_a_module_without_a_readable_version_is_reported_not_crashed(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo")
    _seed(repo)
    make_branch(
        repo,
        "card/broken",
        {"worktree-gate/plugin.yaml": "name: worktree-gate\nversion: latest\n"},
        message="feat(gate): broken manifest",
    )
    head = git(repo, "rev-parse", "card/broken").stdout.strip()

    violations = pr_check.lint_manifests(repo, base_ref="refs/heads/main", head=head)

    assert _codes(violations) == ["MANIFEST_INVALID"]
    assert "worktree-gate" in violations[0].detail


def test_version_ranges_are_compared_numerically() -> None:
    assert pr_check.satisfies("0.2.0", ">=0.2.0,<1.0") is True
    assert pr_check.satisfies("1.0.0", ">=0.2.0,<1.0") is False
    assert pr_check.satisfies("0.3.0", ">=0.2.0,<1.0") is True
    assert pr_check.satisfies("0.1.9", ">=0.2.0,<1.0") is False
    assert pr_check.satisfies("0.2.0", "") is True
    assert pr_check.satisfies("0.2.0", "==0.2.0") is True
