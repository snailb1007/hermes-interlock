"""kanban-ops: board stats, stall observer, profile scaffolding, bundled skills.

`observe` is read-only by design: the local auto-repair path
(`recover()`/`recover_pr_merged()`) is intentionally not shipped, so board state
changes stay with a human or with `worktree-gate heal`.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

try:  # package import when loaded by the plugin loader
    from . import board_stats, observer, scaffold
except ImportError:  # pragma: no cover - plain-module import (tests)
    import board_stats
    import observer
    import scaffold

COMMANDS = ("stats", "observe", "init")
PLUGIN_DIR = Path(__file__).resolve().parent
SKILLS_DIR = PLUGIN_DIR / "skills"
SKILLS = (
    ("observe-board", "Read a Kanban board read-only and report stalled cards once per transition."),
    ("scaffold-profiles", "Scaffold role SOUL files and a plan-first project contract without overwriting."),
)
AUTO_REGISTER_SKILLS = "auto_register_skills"
AUTO_REGISTER_CONTRACT = "auto_register_contract"
SYSTEM_PROMPT_SECTION_ID = "kanban-ops.verification-contract"
VERIFICATION_CONTRACT_MAX_CHARS = 4000
CONTRACT_FILE = PLUGIN_DIR / "templates" / "verification-contract.md"
DB_HELP = "board SQLite file; defaults to the host board"


def _cmd_stats(args: argparse.Namespace) -> int:
    text, code = board_stats.report(args.db)
    print(text, flush=True)
    return code


def _cmd_observe(args: argparse.Namespace) -> int:
    text, code = observer.report(args.db, args.state, stall_seconds=args.stall_seconds)
    print(text, flush=True)
    return code


def _cmd_init(args: argparse.Namespace) -> int:
    roles = [part for token in args.roles or [] for part in str(token).replace(",", " ").split()]
    try:
        result = scaffold.scaffold(
            args.hermes_root,
            args.project,
            roles=roles,
            base_branch=args.base_branch,
            verify_command=args.verify_command,
        )
    except scaffold.ScaffoldError as exc:
        print(f"hermes flow init: {exc}", file=sys.stderr, flush=True)
        return 2
    print(scaffold.render(result), flush=True)
    return 0


def setup(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    subs = parser.add_subparsers(dest="command", required=True)
    stats = subs.add_parser("stats", help="read-only board snapshot")
    stats.add_argument("--db", default=None, help=DB_HELP)
    stats.set_defaults(handler=_cmd_stats)
    observe = subs.add_parser("observe", help="read-only stalled-card observer")
    observe.add_argument("--db", default=None, help=DB_HELP)
    observe.add_argument("--state", default=None, help="dedupe state file; defaults to the host state directory")
    observe.add_argument("--stall-seconds", type=int, default=observer.DEFAULT_STALL_SECONDS)
    observe.set_defaults(handler=_cmd_observe)
    init = subs.add_parser("init", help="scaffold role SOUL files and a plan-first contract")
    init.add_argument("--roles", nargs="*", default=[], help="roles to scaffold; defaults to all four")
    init.add_argument("--hermes-root", default="", help="host root for .agents/<role>/SOUL.md")
    init.add_argument("--project", default=".", help="project directory that receives the plan-first contract")
    init.add_argument("--base-branch", default="")
    init.add_argument("--verify-command", default="make check")
    init.set_defaults(handler=_cmd_init)
    return parser


def dispatch(args: argparse.Namespace) -> int:
    handler = getattr(args, "handler", None)
    return int(handler(args) or 0) if handler is not None else 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hermes-flow")
    setup(parser)
    return dispatch(parser.parse_args(list(argv) if argv is not None else None))


def register_skills(ctx: Any) -> tuple[str, ...]:
    """Register the bundled procedures; a host without the surface simply gets none."""
    register_skill = getattr(ctx, "register_skill", None)
    if register_skill is None:
        return ()
    registered = []
    for name, description in SKILLS:
        path = SKILLS_DIR / name / "SKILL.md"
        if not path.is_file():
            continue
        register_skill(name=name, path=path, description=description)
        registered.append(name)
    return tuple(registered)


def _setting(ctx: Any, key: str) -> bool:
    get_config = getattr(ctx, "get_config", None)
    if get_config is None:
        return True
    try:
        return bool(get_config(key, True))
    except Exception:  # pragma: no cover - rejected config path
        return True


def verification_contract() -> str:
    """The static verification contract; bounded so a session prompt cannot bloat."""
    text = CONTRACT_FILE.read_text(encoding="utf-8").strip()
    if len(text) > VERIFICATION_CONTRACT_MAX_CHARS:  # pragma: no cover - authoring guard
        raise ValueError(f"verification contract is {len(text)} chars; the limit is {VERIFICATION_CONTRACT_MAX_CHARS}")
    return text


def register_verification_contract(ctx: Any) -> bool:
    register_section = getattr(ctx, "register_system_prompt_section", None)
    if register_section is None:
        return False
    register_section(
        SYSTEM_PROMPT_SECTION_ID,
        verification_contract(),
        max_chars=VERIFICATION_CONTRACT_MAX_CHARS,
    )
    return True


def register(ctx: Any) -> None:
    register_cli = getattr(ctx, "register_cli_command", None)
    if register_cli is not None:
        register_cli(
            "flow",
            "Kanban board ops: read-only stats and observer, profile scaffolding",
            setup,
            dispatch,
            description=(
                "`hermes flow stats` and `hermes flow observe` are read-only; "
                "`hermes flow init` scaffolds role SOUL files and a plan-first contract."
            ),
        )
    if _setting(ctx, AUTO_REGISTER_SKILLS):
        register_skills(ctx)
    if _setting(ctx, AUTO_REGISTER_CONTRACT):
        register_verification_contract(ctx)
