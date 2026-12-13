import hashlib
from pathlib import Path

import pytest
import scaffold


def tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def roots(tmp_path):
    hermes_root = tmp_path / "hermes"
    project = tmp_path / "project"
    project.mkdir()
    return hermes_root, project


def build(hermes_root, project, roles=("builder", "reviewer"), **kwargs):
    return scaffold.scaffold(
        hermes_root,
        project,
        roles=list(roles),
        base_branch=kwargs.get("base_branch", "chore/dev-setup"),
        verify_command=kwargs.get("verify_command", "make check && make validate"),
    )


def test_emits_a_soul_per_requested_role_plus_one_contract(roots):
    hermes_root, project = roots
    result = build(hermes_root, project)
    assert (hermes_root / ".agents" / "builder" / "SOUL.md").is_file()
    assert (hermes_root / ".agents" / "reviewer" / "SOUL.md").is_file()
    assert (project / "AGENTS.md").is_file()
    assert not (hermes_root / ".agents" / "scout").exists()
    assert [p.name for p in result.souls] == ["SOUL.md", "SOUL.md"]
    assert result.contract == project / "AGENTS.md"
    assert result.skipped == ()


def test_default_roles_cover_all_four(tmp_path):
    hermes_root = tmp_path / "hermes"
    project = tmp_path / "project"
    result = scaffold.scaffold(hermes_root, project, roles=[], base_branch="main", verify_command="make check")
    assert [p.parent.name for p in result.souls] == ["builder", "orchestrator", "reviewer", "scout"]


def test_second_run_is_byte_identical_and_writes_nothing(roots):
    hermes_root, project = roots
    build(hermes_root, project)
    first = tree(hermes_root), tree(project)
    result = build(hermes_root, project)
    second = tree(hermes_root), tree(project)
    assert first == second
    assert result.souls == ()
    assert result.fragments == ()
    assert result.contract is None
    assert len(result.skipped) == 5


def test_existing_contract_is_never_rewritten(roots):
    hermes_root, project = roots
    contract = project / "AGENTS.md"
    contract.write_text("hand owned\n", encoding="utf-8")
    result = build(hermes_root, project)
    assert contract.read_text(encoding="utf-8") == "hand owned\n"
    assert contract in result.skipped
    assert result.contract is None


def test_existing_soul_is_never_rewritten(roots):
    hermes_root, project = roots
    soul = hermes_root / ".agents" / "builder" / "SOUL.md"
    soul.parent.mkdir(parents=True)
    soul.write_text("operator edits\n", encoding="utf-8")
    result = build(hermes_root, project)
    assert soul.read_text(encoding="utf-8") == "operator edits\n"
    assert soul in result.skipped


def test_unknown_role_raises_and_leaves_nothing_on_disk(roots):
    hermes_root, project = roots
    with pytest.raises(scaffold.ScaffoldError) as excinfo:
        build(hermes_root, project, roles=("builder", "janitor"))
    assert "janitor" in str(excinfo.value)
    assert list(project.iterdir()) == []
    assert not hermes_root.exists()


def test_unknown_role_does_not_create_any_directory(tmp_path):
    hermes_root = tmp_path / "hermes"
    project = tmp_path / "project"
    with pytest.raises(scaffold.ScaffoldError):
        scaffold.scaffold(hermes_root, project, roles=["nope"])
    assert not hermes_root.exists()
    assert not project.exists()


def test_contract_names_the_base_branch_verify_command_and_no_push_rule(roots):
    hermes_root, project = roots
    build(hermes_root, project, base_branch="chore/dev-setup", verify_command="make check && make validate")
    text = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "chore/dev-setup" in text
    assert "make check && make validate" in text
    assert "never push" in text.lower() or "no-push" in text.lower() or "do not push" in text.lower()
    assert "builder" in text
    assert "plan" in text.lower()


def test_generated_tree_contains_no_absolute_paths(roots):
    hermes_root, project = roots
    build(hermes_root, project)
    for path in list(hermes_root.rglob("*")) + list(project.rglob("*")):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            assert not line.startswith("/"), f"{path}: absolute path in generated content"
            assert str(hermes_root) not in line
            assert str(project) not in line
            assert "hermes-interlock" not in line


def test_contract_template_is_not_named_agents_md(roots):
    assert scaffold.TEMPLATES_DIR.is_dir()
    assert (scaffold.TEMPLATES_DIR / "agents-md.md").is_file()
    assert not any(path.name in {"AGENTS.md", "SOUL.md", "config.yaml"} for path in scaffold.TEMPLATES_DIR.rglob("*"))


def test_roles_are_rendered_with_their_mode(roots):
    hermes_root, project = roots
    build(hermes_root, project, roles=("builder", "reviewer"))
    text = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "`builder` (rw)" in text
    assert "`reviewer` (readonly)" in text


def test_sorted_roles_make_the_contract_order_stable(tmp_path):
    first_root, first_project = tmp_path / "a-hermes", tmp_path / "a-project"
    second_root, second_project = tmp_path / "b-hermes", tmp_path / "b-project"
    build(first_root, first_project, roles=("reviewer", "builder"))
    build(second_root, second_project, roles=("builder", "reviewer"))
    first = (first_project / "AGENTS.md").read_text(encoding="utf-8")
    second = (second_project / "AGENTS.md").read_text(encoding="utf-8")
    assert first == second


def test_cli_init_writes_the_tree(roots, capsys):
    import kanban_ops_plugin as plugin

    hermes_root, project = roots
    code = plugin.main(
        [
            "init",
            "--hermes-root",
            str(hermes_root),
            "--project",
            str(project),
            "--roles",
            "builder",
            "--base-branch",
            "chore/dev-setup",
            "--verify-command",
            "make check",
        ]
    )
    assert code == 0
    assert (hermes_root / ".agents" / "builder" / "SOUL.md").is_file()
    assert (project / "AGENTS.md").is_file()
    assert capsys.readouterr().out.strip()


def test_cli_init_with_unknown_role_fails_and_writes_nothing(roots, capsys):
    import kanban_ops_plugin as plugin

    hermes_root, project = roots
    code = plugin.main(
        ["init", "--hermes-root", str(hermes_root), "--project", str(project), "--roles", "builder,juggler"]
    )
    assert code != 0
    assert list(project.iterdir()) == []
    assert not hermes_root.exists()
    assert "juggler" in capsys.readouterr().err


def test_emits_a_role_guard_fragment_per_role(roots):
    hermes_root, project = roots
    result = build(hermes_root, project)
    builder_fragment = hermes_root / ".agents" / "builder" / "role-guard.fragment.yaml"
    reviewer_fragment = hermes_root / ".agents" / "reviewer" / "role-guard.fragment.yaml"
    assert result.fragments == (builder_fragment, reviewer_fragment)
    text = builder_fragment.read_text(encoding="utf-8")
    assert "mode: rw" in text
    assert "builder" in text
    assert "allow_push: false" in text
    assert "mode: readonly" in reviewer_fragment.read_text(encoding="utf-8")


def test_fragment_keys_are_real_role_guard_settings(roots):
    hermes_root, project = roots
    build(hermes_root, project, roles=("orchestrator", "scout"))
    orchestrator = (hermes_root / ".agents" / "orchestrator" / "role-guard.fragment.yaml").read_text(encoding="utf-8")
    scout = (hermes_root / ".agents" / "scout" / "role-guard.fragment.yaml").read_text(encoding="utf-8")
    assert "mode: docs_only" in orchestrator
    assert "orchestrator_write_globs" in orchestrator
    assert "mode: readonly" in scout
    for text in (orchestrator, scout):
        assert "worker_profiles" in text
        assert "role_overrides" in text


def test_no_emitted_filename_is_a_forbidden_control_file(roots):
    hermes_root, project = roots
    build(hermes_root, project)
    emitted = {path.name for path in list(hermes_root.rglob("*")) + list(project.rglob("*")) if path.is_file()}
    assert emitted == {"SOUL.md", "role-guard.fragment.yaml", "AGENTS.md"}


def test_existing_profile_control_files_are_untouched(roots):
    hermes_root, project = roots
    profile = hermes_root / "profiles" / "builder"
    (profile / "plugins").mkdir(parents=True)
    (profile / "config.yaml").write_text("operator: true\n", encoding="utf-8")
    (profile / "plugins" / "mine.py").write_text("# mine\n", encoding="utf-8")
    build(hermes_root, project)
    assert (profile / "config.yaml").read_text(encoding="utf-8") == "operator: true\n"
    assert (profile / "plugins" / "mine.py").read_text(encoding="utf-8") == "# mine\n"
    assert sorted(path.name for path in profile.iterdir()) == ["config.yaml", "plugins"]
