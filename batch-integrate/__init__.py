"""batch-integrate: merge card branches, derive PR metadata, lint the PR contract.

The CLI surface is declared here so `hermes integrate ...` exists; the merge,
push and `gh` calls are not implemented in this build and exit 2 with a clear
message rather than pretending to run.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Any

COMMANDS = ("run", "pr-metadata", "pr-check")


def _unimplemented(name: str) -> int:
    print(f"hermes integrate {name}: not implemented in this build", flush=True)
    return 2


def setup(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    subs = parser.add_subparsers(dest="command", required=True)
    for name in COMMANDS:
        sub = subs.add_parser(name)
        sub.add_argument("rest", nargs="*")
        sub.set_defaults(handler=lambda _args, _name=name: _unimplemented(_name))
    return parser


def dispatch(args: argparse.Namespace) -> int:
    return int(getattr(args, "handler", lambda _a: _unimplemented(""))(args) or 0)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hermes-integrate")
    setup(parser)
    return dispatch(parser.parse_args(list(argv) if argv is not None else None))


def register(ctx: Any) -> None:
    register_cli = getattr(ctx, "register_cli_command", None)
    if register_cli is None:
        return
    register_cli(
        "integrate",
        "Batch merge card branches and gate the PR contract",
        setup,
        dispatch,
        description="Ephemeral integration worktree, preset verification, PR metadata and pr-check lint.",
    )
