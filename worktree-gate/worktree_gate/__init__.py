"""worktree-gate: board manifests, task worktrees, verification, receipts."""

from __future__ import annotations

from typing import Any

__version__ = "0.2.0"


def register(ctx: Any) -> None:
    """Expose ``hermes gate <subcommand>``; the ``hermes-gate`` script works without a host."""
    from .cli import dispatch, setup

    register_cli = getattr(ctx, "register_cli_command", None)
    if register_cli is None:  # pragma: no cover - host without CLI registration
        return
    register_cli(
        "gate",
        "Worktree, verification and review-evidence gate",
        setup,
        dispatch,
        description="Prepare task worktrees, run presets under one host-wide lock, collect signed review receipts.",
    )
