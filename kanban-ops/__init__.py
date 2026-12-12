"""kanban-ops: board stats, stall observer, profile scaffolding, bundled skills.

`observe` is read-only by design: the local auto-repair path
(`recover()`/`recover_pr_merged()`) is intentionally not shipped, so board state
changes stay with a human or with `worktree-gate heal`.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Any

COMMANDS = ("observe", "init")


def _unimplemented(name: str) -> int:
    print(f"hermes flow {name}: not implemented in this build", flush=True)
    return 2


def setup(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    subs = parser.add_subparsers(dest="command", required=True)
    observe = subs.add_parser("observe", help="read-only stalled-card observer")
    observe.add_argument("--home")
    observe.add_argument("--dry-run", action="store_true")
    observe.set_defaults(handler=lambda _a: _unimplemented("observe"))
    init = subs.add_parser("init", help="scaffold worker profiles and shared config")
    init.add_argument("--profiles", nargs="*")
    init.set_defaults(handler=lambda _a: _unimplemented("init"))
    return parser


def dispatch(args: argparse.Namespace) -> int:
    return int(getattr(args, "handler", lambda _a: _unimplemented(""))(args) or 0)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hermes-flow")
    setup(parser)
    return dispatch(parser.parse_args(list(argv) if argv is not None else None))


def register(ctx: Any) -> None:
    register_cli = getattr(ctx, "register_cli_command", None)
    if register_cli is not None:
        register_cli(
            "flow",
            "Kanban board ops: read-only observer and profile scaffolding",
            setup,
            dispatch,
            description="`hermes flow observe` is read-only; `hermes flow init` scaffolds worker profiles.",
        )
