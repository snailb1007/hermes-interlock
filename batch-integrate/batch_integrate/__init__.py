"""batch-integrate: merge card branches, derive PR metadata, lint the PR contract.

The package never imports another module from this repository, so the receipt
shape is the contract. At runtime it needs ``git``, ``gh`` for ``--open-pr``,
and PyYAML for the optional shared config file (as declared in plugin.yaml).
"""

from __future__ import annotations

from typing import Any

COMMANDS = ("run", "pr-metadata", "pr-check")


def register(ctx: Any) -> None:
    from .cli import dispatch, setup

    register_cli = getattr(ctx, "register_cli_command", None)
    if register_cli is None:
        return
    register_cli(
        "integrate",
        "Batch merge card branches and gate the PR contract",
        setup,
        dispatch,
        description="Ephemeral integration worktree, preset gate, PR metadata and pr-check lint.",
    )


__all__ = ["COMMANDS", "register"]
