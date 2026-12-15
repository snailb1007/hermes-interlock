"""``hermes gate <subcommand>`` and the standalone ``hermes-gate`` console script.

``verify`` is the only command that executes board code, and it does so on a
single host-wide queue: one ``flock`` on ``<state_dir>/verify.lock`` serialises
every verification across every board (``lock_free`` skips only the per-preset
guard, never that host lock), the child environment is reduced to ``SAFE_ENV``
plus ``HERMES_EVIDENCE_DIR``, and each run is supervised as a process group so a
timeout kills the whole group (SIGTERM, then SIGKILL after a grace period).
Both output streams are captured into the run's evidence directory, and the
signed receipt is published atomically.

Commands that are specified but not implemented in this build raise
``NOT_IMPLEMENTED`` instead of pretending to work.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from . import config, evidence, manifest, verify, worktrees
from .errors import ContractError

BOARDS_SUBDIR = ("kanban", "boards")


def resolve_board(arg_board: str | None, env: Mapping[str, str] | None = None) -> str:
    """``--board`` > ``HERMES_KANBAN_BOARD`` > fail closed."""
    source = os.environ if env is None else env
    board = (arg_board or source.get("HERMES_KANBAN_BOARD") or "").strip()
    if not board:
        raise ContractError("MANIFEST_MISSING", "no board: pass --board or set HERMES_KANBAN_BOARD")
    if not manifest.BOARD_SLUG.match(board):
        raise ContractError("MANIFEST_INVALID", f"board_slug {board!r}")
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


def _head_sha(repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def cmd_verify(args: argparse.Namespace) -> int:
    """Run one preset on the host-wide queue and publish a signed receipt."""
    if args.functional_only:
        raise ContractError("NOT_IMPLEMENTED", "`hermes gate verify --functional-only`")
    root = config.hermes_root()
    settings = config.load_settings(root=root)
    board = resolve_board(args.board)
    loaded = load_board(board, settings, root)
    if loaded.board_slug != board:
        raise ContractError("MANIFEST_INVALID", f"board_slug {loaded.board_slug!r} does not match board {board!r}")
    preset = loaded.presets.get(args.preset)
    if preset is None:
        raise ContractError("PRESET_UNKNOWN", args.preset)
    task = (args.task or os.environ.get("HERMES_KANBAN_TASK") or "").strip()
    if not task:
        raise ContractError("TASK_INVALID", "pass --task or set HERMES_KANBAN_TASK")
    worktrees.validate_task(task)
    profile = (args.profile or os.environ.get("HERMES_PROFILE") or "builder").strip()
    repo_root = Path(args.repo).expanduser() if args.repo else loaded.repo_root
    if not settings.evidence_key_file:
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", "set HERMES_GATE_EVIDENCE_KEY_FILE")
    forbidden_roots = (
        (repo_root,) if repo_root.resolve() == loaded.repo_root.resolve() else (repo_root, loaded.repo_root)
    )
    key = evidence.validate_key(settings.evidence_key_file, forbidden_roots=forbidden_roots)

    result = verify.run_preset(
        preset,
        board=board,
        task=task,
        repo_root=repo_root,
        state_dir=settings.state_dir,
        lock_timeout_seconds=settings.lock_timeout_seconds,
        extra_safe_env=settings.extra_safe_env,
        profile=profile,
        default_timeout_seconds=settings.cmd_timeout_seconds,
    )
    receipt = evidence.build_receipt(
        board=board,
        task=task,
        head=_head_sha(repo_root),
        preset=preset.name,
        exit_code=result.exit_code,
        started=result.started,
        ended=result.ended,
        runner=profile,
    )
    path = evidence.write_receipt(settings.receipts_dir, board, task, receipt, evidence.sign(key, receipt))
    print(
        json.dumps(
            {
                "board": board,
                "task": task,
                "preset": preset.name,
                "exit_code": result.exit_code,
                "timed_out": result.timed_out,
                "receipt": str(path),
                "raw_output_paths": [str(item) for item in result.output_paths],
                "cleanup": list(result.cleanup),
            },
            sort_keys=True,
        )
    )
    if result.timed_out:
        raise ContractError("COMMAND_TIMEOUT", f"{preset.name}: {result.evidence_dir}")
    return result.exit_code


def cmd_allowlist(args: argparse.Namespace) -> int:
    return _not_implemented("allowlist")


def _layout(args: argparse.Namespace) -> tuple[worktrees.Layout, str]:
    """Manifest layout when one is readable, Python defaults otherwise."""
    root = config.hermes_root()
    settings = config.load_settings(root=root)
    board = (args.board or os.environ.get("HERMES_KANBAN_BOARD") or "").strip()
    repo_override = Path(args.repo).expanduser() if args.repo else None
    layout: worktrees.Layout | None = None
    source = "default"
    if board:
        path = manifest_path(board, root)
        if path.is_file():
            loaded = load_board(board, settings, root)
            layout = worktrees.Layout(
                repo_root=repo_override or loaded.repo_root,
                worktree_dir=loaded.worktree_dir,
                branch_prefix=loaded.branch_prefix,
                base_ref=loaded.base_ref,
            )
            source = "manifest"
    if layout is None:
        layout = worktrees.Layout(repo_root=repo_override or worktrees.discover_repo_root())
    return layout, source


def cmd_prepare(args: argparse.Namespace) -> int:
    layout, source = _layout(args)
    result = worktrees.prepare(args.task, layout)
    print(f"prepared {result.path} ({result.action}, branch {result.branch}, layout {source})")
    return 0


def cmd_heal(args: argparse.Namespace) -> int:
    layout, source = _layout(args)
    result = worktrees.heal(args.task, layout)
    print(f"healed {result.path} ({result.action}, branch {result.branch}, layout {source})")
    return 0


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

    prepare = subs.add_parser(
        "prepare",
        help="materialize a task worktree from the board manifest (idempotent)",
        description=(
            "Materialize a task worktree at <repo>/<worktree_dir>/<task> on branch <branch_prefix><task>. "
            "The layout comes from the board manifest; without one, Python defaults apply "
            "(.worktrees, wt/, HEAD), so no shell hook is required. Re-running is idempotent: an existing "
            "registered worktree is left unchanged, and a worktree whose directory was removed is re-attached "
            "to its existing branch."
        ),
    )
    prepare.add_argument("task")
    prepare.add_argument("--board")
    prepare.add_argument("--repo", help="repo root (default: the manifest repo_root, else the current git work tree)")
    prepare.set_defaults(handler=cmd_prepare)

    heal = subs.add_parser(
        "heal",
        help="repair a missing or stale task worktree without discarding local work",
        description=(
            "Recreate a missing task worktree or re-register a stale one. Local work is never discarded: a "
            "worktree with commits beyond the base ref is refused, and uncommitted changes are left intact."
        ),
    )
    heal.add_argument("task")
    heal.add_argument("--board")
    heal.add_argument("--repo", help="repo root (default: the manifest repo_root, else the current git work tree)")
    heal.set_defaults(handler=cmd_heal)

    verify = subs.add_parser(
        "verify",
        help="run one preset under the host-wide lock",
        description=(
            "Run one board preset on the host-wide verification queue. The queue is one flock on the shared "
            "state_dir (HERMES_GATE_STATE_DIR), not one per board, so every verify run serialises host-wide: "
            "two boards cannot build at the same time. A lock_free preset still takes that host lock; the flag "
            "only skips the per-preset concurrency guard."
        ),
        epilog=(
            "Child environment: only SAFE_ENV names, the host's extra_safe_env and the preset's env_by_profile "
            "allowlist are inherited, plus HERMES_EVIDENCE_DIR; agent tokens and other secrets never reach the "
            "build. Timeout: preset timeout_seconds (0 uses cmd_timeout_seconds; 0 there means none) sends SIGTERM "
            "to the whole process group, then SIGKILL after a grace period, and the direct child is always reaped, "
            "so no orphan or zombie survives. cleanup_hooks run after the preset under the same supervision. Stdout "
            "and stderr are drained, bounded and reported as raw_output_paths; the signed receipt is written "
            "atomically (tmp + rename)."
        ),
    )
    verify.add_argument("preset")
    verify.add_argument("--board")
    verify.add_argument("--task")
    verify.add_argument(
        "--repo", help="tree to run the preset in (default: the manifest repo_root, e.g. a task worktree)"
    )
    verify.add_argument("--profile", help="profile name for env_by_profile and the receipt runner field")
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
