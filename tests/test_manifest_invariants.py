"""Repo-level invariants that no single module owns.

The yaml shared-config path (`<hermes_root>/role-guard.yaml`,
`<hermes_root>/worktree-gate.yaml`) is implemented with a bare `import yaml`
inside a `try/except ImportError`. That is deliberate - a plugin must not fail to
load because an optional dependency is absent - but it means a missing PyYAML is
silent: the config file is skipped and every setting falls back to its default.

That silence is exactly how the first real CI run went red while the local suite
was green (the local interpreter had PyYAML through PYTHONPATH, the runner did
not). The manifests therefore have to declare the dependency, and this test is
the guard that keeps them honest.
"""

from pathlib import Path

import pytest
import yaml

MODULES = ["role-guard", "worktree-gate", "batch-integrate", "kanban-ops"]
YAML_USERS = ["role-guard", "worktree-gate", "batch-integrate"]


def _manifest(module: str) -> dict:
    path = Path(__file__).resolve().parents[1] / module / "plugin.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("module", MODULES)
def test_manifest_homepage_points_at_the_real_repository(module: str) -> None:
    homepage = _manifest(module)["homepage"]
    assert homepage.startswith("https://github.com/snailb1007/hermes-interlock/tree/dev/"), homepage


@pytest.mark.parametrize("module", YAML_USERS)
def test_yaml_users_declare_pyyaml(module: str) -> None:
    deps = [dep.lower() for dep in (_manifest(module).get("python_dependencies") or [])]
    assert any(dep.startswith("pyyaml") for dep in deps), (
        f"{module}/plugin.yaml must declare PyYAML: `hermes plugins validate --install-deps` and "
        "`hermes plugins install` only install what the manifest declares, and without the package "
        "the shared yaml config is ignored without an error"
    )
