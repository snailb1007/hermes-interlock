"""worktree-gate: board manifests, task worktrees, verification, receipts."""

from __future__ import annotations

from typing import Any

__version__ = "0.2.0"


def register(ctx: Any) -> None:
    """Expose ``hermes gate <subcommand>`` and the ``pre_verify`` receipt gate."""
    from .cli import dispatch, setup
    from .preverify import register_hook

    register_cli = getattr(ctx, "register_cli_command", None)
    if register_cli is not None:
        register_cli(
            "gate",
            "Worktree, verification and review-evidence gate",
            setup,
            dispatch,
            description="Prepare task worktrees, run presets under one host-wide lock, collect signed review receipts.",
        )
    register_hook(ctx)
