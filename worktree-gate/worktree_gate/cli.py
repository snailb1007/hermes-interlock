"""``hermes gate <subcommand>`` and the standalone ``hermes-gate`` console script.

Commands that are specified but not implemented in this build raise
``NOT_IMPLEMENTED`` instead of pretending to work.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from . import config, evidence, manifest
from .errors import ContractError

BOARDS_SUBDIR = ("kanban", "boards")


def resolve_board(arg_board: str | None, env: Mapping[str, str] | None = None) -> str:
    """``--board`` > ``HERMES_KANBAN_BOARD`` > fail closed."""
    source = os.environ if env is None else env
    board = (arg_board or source.get("HERMES_KANBAN_BOARD") or "").strip()
    if not board:
        raise ContractError("MANIFEST_MISSING", "no board: pass --board or set HERMES_KANBAN_BOARD")
    return board


def manifest_path(board: str, root: Path | None = None) -> Path:
    return (root or config.hermes_root()).joinpath(*BOARDS_SUBDIR, board, "orchestration.json")


def load_board(board: str, settings: config.Settings | None = None, root: Path | None = None) -> manifest.Manifest:
    path = manifest_path(board, root)
    overlay = None
    if settings is not None and settings.allow_repo_overlay:
        raw = manifest.load_json(path)
        overlay = manifest.load_overlay(Path(str(raw["repo_root"])), str(raw["base_ref"]), board)
    return manifest.load_manifest(path, overlay=overlay)


def _not_implemented(name: str) -> int:
    raise ContractError("NOT_IMPLEMENTED", f"`hermes gate {name}`")


def cmd_doctor(args: argparse.Namespace) -> int:
    root = config.hermes_root()
    settings = config.load_settings(root=root)
    print(f"hermes_root       {root}")
    print(
        f"shared_config     {config.shared_config_path(root)}"
        f"{'' if config.shared_config_path(root).is_file() else ' (absent)'}"
    )
    print(f"state_dir         {settings.state_dir}")
    print(f"lock              {settings.lock_path}")
    print(f"receipts          {settings.receipts_dir}")
    key = settings.evidence_key_file
    if not key:
        print("evidence_key      <unset> (verification receipts cannot be signed)")
    else:
        try:
            evidence.validate_key(key)
            print(f"evidence_key      {key} (usable)")
        except ContractError as exc:
            print(f"evidence_key      {key} ({exc})")
    board = args.board or os.environ.get("HERMES_KANBAN_BOARD")
    if board:
        try:
            loaded = load_board(board, settings, root)
            print(
                f"manifest          {manifest_path(board, root)} (v{loaded.schema_version}, "
                f"{len(loaded.presets)} presets)"
            )
        except ContractError as exc:
            print(f"manifest          {exc}")
    print(
        "hermes-gate       "
        + (
            "on PATH"
            if any((Path(p) / "hermes-gate").exists() for p in os.environ.get("PATH", "").split(os.pathsep) if p)
            else "not on PATH"
        )
    )
    return 0


def cmd_keygen(args: argparse.Namespace) -> int:
    out = args.out or str(config.load_settings().state_dir / "receipt.key")
    path = evidence.keygen(out, force=args.force)
    print(f"created {path} (mode 0600, {evidence.KEY_MIN_BYTES} bytes)")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    settings = config.load_settings()
    loaded = load_board(resolve_board(args.board), settings)
    print(f"board {loaded.board_slug} v{loaded.schema_version} repo={loaded.repo_root} base={loaded.base_ref}")
    for preset in loaded.presets.values():
        bits = [f"source={preset.source}"]
        if preset.lock_free:
            bits.append("lock_free")
        if preset.timeout_seconds:
            bits.append(f"timeout={preset.timeout_seconds}s")
        if preset.workdir:
            bits.append(f"workdir={preset.workdir}")
        print(f"  {preset.name:32} {preset.command[:80]}  [{', '.join(bits)}]")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    settings = config.load_settings()
    loaded = load_board(resolve_board(args.board), settings)
    if args.preset not in loaded.presets:
        raise ContractError("PRESET_UNKNOWN", args.preset)
    return _not_implemented("verify")


def cmd_allowlist(args: argparse.Namespace) -> int:
    return _not_implemented("allowlist")


def dispatch(args: argparse.Namespace) -> int:
    handler = getattr(args, "handler", None)
    if handler is None:  # pragma: no cover - argparse always sets it
        raise ContractError("NOT_IMPLEMENTED", "no subcommand")
    return int(handler(args) or 0)


def setup(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Attach every `gate` subcommand; used by `hermes gate` and `hermes-gate`."""
    subs = parser.add_subparsers(dest="command", required=True)

    doctor = subs.add_parser("doctor", help="show resolved paths, key status, manifest health")
    doctor.add_argument("--board")
    doctor.set_defaults(handler=cmd_doctor)

    keygen = subs.add_parser("keygen", help="create a 0600 HMAC key (never overwrites)")
    keygen.add_argument("--out")
    keygen.add_argument("--force", action="store_true")
    keygen.set_defaults(handler=cmd_keygen)

    check = subs.add_parser("check", help="validate a board manifest and list presets")
    check.add_argument("--board")
    check.set_defaults(handler=cmd_check)

    for name, help_text in (
        ("prepare", "materialize a task worktree"),
        ("heal", "repair a diverged or interrupted worktree"),
        ("collect", "collect signed receipts for a head commit"),
        ("review-run", "run the review harness for a task"),
        ("migrate-presets", "report presets orphaned between .conf and manifests"),
        ("approve-merge", "human-only TTY merge attestation"),
        ("harvest-check", "check that a merged task was harvested"),
        ("reclaim", "reclaim finished worktrees"),
    ):
        sub = subs.add_parser(name, help=help_text)
        sub.add_argument("rest", nargs="*")
        sub.set_defaults(handler=lambda _a, _n=name: _not_implemented(_n))

    verify = subs.add_parser("verify", help="run one preset under the host-wide lock")
    verify.add_argument("preset")
    verify.add_argument("--board")
    verify.add_argument("--task")
    verify.add_argument("--functional-only", action="store_true")
    verify.set_defaults(handler=cmd_verify)

    allowlist = subs.add_parser("allowlist", help="diff the reviewer command allowlist (read-only)")
    allowlist.add_argument("--board")
    allowlist.add_argument("--profile", default="reviewer")
    allowlist.add_argument("--runner", default="hermes-gate")
    group = allowlist.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--print", dest="print_", action="store_true")
    allowlist.set_defaults(handler=cmd_allowlist)
    return parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hermes-gate", description="Worktree, verification and review-evidence gate")
    return setup(parser)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return dispatch(args)
    except ContractError as exc:
        print(f"hermes-gate: {exc}", file=sys.stderr)
        return 2


def command_entry(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - CLI shim
    return main(argv)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
