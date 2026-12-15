"""``hermes gate <subcommand>`` and the standalone ``hermes-gate`` console script.

``verify`` is the only command that executes board code, and it does so on a
single host-wide queue: one ``flock`` on ``<state_dir>/verify.lock`` serialises
every verification across every board (``lock_free`` skips only the per-preset
guard, never that host lock), the child environment is reduced to ``SAFE_ENV``
plus ``HERMES_EVIDENCE_DIR``, and each run is supervised as a process group so a
timeout kills the whole group (SIGTERM, then SIGKILL after a grace period).
Both output streams are captured into the run's evidence directory, and the
signed receipt is published atomically.

``collect`` and ``review-run`` are readers: they verify existing receipts with
the one host-shared key (``<state_dir>/receipt.key``, or
``HERMES_GATE_EVIDENCE_KEY_FILE``) across every profile evidence directory -
``<hermes_root>/profiles/<name>/evidence``, an explicit ``--evidence-dir``,
``HERMES_EVIDENCE_DIR`` - and the verify runner's own ``<state_dir>/receipts``
last, which stays optional. Receipt v2 names the signing key in
``builder.keyid``, so a receipt from another key fails as
``EVIDENCE_FOREIGN_KEY`` rather than as a tamper; a v1 receipt is refused unless
``--allow-v1-receipt`` is passed. ``review-run`` decides ``ready`` or
``blocked`` from those receipts and prints the paths it used.

Commands that are specified but not implemented in this build raise
``NOT_IMPLEMENTED`` instead of pretending to work.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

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


def _receipt_key_path(settings: config.Settings) -> Path:
    """The host-shared key file: the configured path, else ``<state_dir>/receipt.key``."""
    configured = (settings.evidence_key_file or "").strip()
    if configured:
        return Path(configured).expanduser()
    return settings.state_dir / evidence.RECEIPT_KEY_NAME


def _receipt_key(settings: config.Settings, *, forbidden_roots: tuple[Path, ...] = ()) -> bytes:
    return evidence.validate_key(_receipt_key_path(settings), forbidden_roots=forbidden_roots)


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
    key = _receipt_key_path(settings)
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
    out = args.out or str(config.load_settings().state_dir / evidence.RECEIPT_KEY_NAME)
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


def _git_field(repo_root: Path, rev: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo_root), "rev-parse", rev], capture_output=True, text=True, check=False)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _git_dirty(repo_root: Path) -> bool:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "status", "--porcelain"], capture_output=True, text=True, check=False
    )
    return proc.returncode != 0 or bool(proc.stdout.strip())


def _resolve_task(arg_task: str | None) -> str:
    task = (arg_task or os.environ.get("HERMES_KANBAN_TASK") or "").strip()
    if not task:
        raise ContractError("TASK_INVALID", "pass --task or set HERMES_KANBAN_TASK")
    worktrees.validate_task(task)
    return task


def _manifest_digest(path: Path) -> str:
    try:
        return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as exc:
        raise ContractError("MANIFEST_MISSING", f"{path}: {exc}") from exc


def receipt_dirs(args: argparse.Namespace, root: Path, settings: config.Settings) -> tuple[Path, ...]:
    """Every directory this host may hold receipts in, deduplicated and ordered."""
    candidates = [Path(item).expanduser() for item in (getattr(args, "evidence_dir", None) or ())]
    from_env = (os.environ.get("HERMES_EVIDENCE_DIR") or "").strip()
    if from_env:
        candidates.append(Path(from_env).expanduser())
    candidates.extend(evidence.profile_evidence_dirs(root))
    candidates.append(settings.receipts_dir)
    seen: set[Path] = set()
    ordered: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return tuple(ordered)


def collect_receipts(
    dirs: Sequence[Path],
    key: bytes,
    *,
    board: str = "",
    task: str = "",
    commit: str = "",
    allow_legacy: bool = False,
) -> dict[str, Any]:
    """Verify every receipt in ``dirs``; report the accepted ones and every refusal."""
    verified: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for directory in dirs:
        for path in evidence.read_receipts(directory):
            try:
                receipt, signature = evidence.read_receipt(path)
            except ContractError as exc:
                rejected.append({"path": str(path), "code": exc.code, "detail": exc.detail})
                continue
            fields = evidence.describe(receipt)
            try:
                version = evidence.check_receipt(receipt, signature, key, allow_legacy=allow_legacy, path=path)
            except ContractError as exc:
                rejected.append({**fields, "path": str(path), "code": exc.code, "detail": exc.detail})
                continue
            if board and fields["board"] != board:
                continue
            if task and fields["task"] != task:
                continue
            if commit and fields["commit"] != commit:
                continue
            verified.append({**fields, "version": version, "path": str(path)})
    verified.sort(key=lambda item: (item["board"], item["task"], item["preset"], item["path"]))
    rejected.sort(key=lambda item: item["path"])
    return {"dirs": [str(directory) for directory in dirs], "verified": verified, "rejected": rejected}


def cmd_collect(args: argparse.Namespace) -> int:
    """Verify receipts across the profile evidence dirs; exit 1 if any is refused."""
    root = config.hermes_root()
    settings = config.load_settings(root=root)
    key = _receipt_key(settings)
    report = collect_receipts(
        receipt_dirs(args, root, settings),
        key,
        board=(args.board or "").strip(),
        task=(args.task or "").strip(),
        commit=(args.head or "").strip(),
        allow_legacy=args.allow_v1_receipt,
    )
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        for item in report["verified"]:
            print(f"verified {item['board']}/{item['task']} {item['preset']} {item['commit'][:12]} {item['path']}")
        for item in report["rejected"]:
            print(f"rejected {item['path']} {item['code']}: {item['detail']}")
        for directory in report["dirs"]:
            print(f"searched {directory}")
        print(f"verified {len(report['verified'])}, rejected {len(report['rejected'])}")
    return 1 if report["rejected"] else 0


def _receipt_priority(item: Mapping[str, Any]) -> tuple[float, str]:
    raw = item.get("recorded_at")
    stamp = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else float("-inf")
    return (-stamp, str(item.get("path", "")))


def _blocks_task(item: Mapping[str, Any], board: str, task: str) -> bool:
    item_board = item.get("board")
    item_task = item.get("task")
    if item_board == board and item_task == task:
        return True
    if not item_board and not item_task:
        name = Path(str(item.get("path", ""))).name
        return name.startswith(f"{board}--{task}--") or "--" not in name
    return False


def cmd_review_run(args: argparse.Namespace) -> int:
    """Decide ready/blocked from the receipts of one task at one commit."""
    root = config.hermes_root()
    settings = config.load_settings(root=root)
    board = resolve_board(args.board)
    loaded = load_board(board, settings, root)
    task = _resolve_task(args.task)
    repo_root = Path(args.repo).expanduser() if args.repo else loaded.repo_root
    commit = (args.head or "").strip() or _git_field(repo_root, "HEAD")
    if not commit:
        raise ContractError("WORKTREE_MISSING", f"cannot resolve HEAD in {repo_root}")
    expected_manifest = _manifest_digest(manifest_path(board, root))
    expected_tree = _git_field(repo_root, f"{commit}^{{tree}}")
    required = tuple(dict.fromkeys(args.require)) if args.require else tuple(sorted(loaded.presets))
    unknown = [name for name in required if name not in loaded.presets]
    if unknown:
        raise ContractError("PRESET_UNKNOWN", ", ".join(unknown))
    key = _receipt_key(settings)
    report = collect_receipts(
        receipt_dirs(args, root, settings),
        key,
        board=board,
        task=task,
        commit=commit,
        allow_legacy=args.allow_v1_receipt,
    )
    findings: list[dict[str, Any]] = []
    for preset in required:
        candidates = [
            item
            for item in report["verified"]
            if item["preset"] == preset
            and (
                item.get("version") == 1
                or (
                    item.get("manifest") == expected_manifest
                    and (not expected_tree or item.get("tree") == expected_tree)
                )
            )
        ]
        passing = [item for item in candidates if item["exit_code"] == 0 and not item.get("timed_out")]
        if passing:
            chosen = min(passing, key=_receipt_priority)
            findings.append({"preset": preset, "status": "verified", "receipt": chosen["path"]})
        else:
            findings.append({"preset": preset, "status": "failing" if candidates else "missing", "receipt": None})
    blocking = [item for item in report["rejected"] if _blocks_task(item, board, task)]
    ready = all(item["status"] == "verified" for item in findings) and not blocking
    decision = "ready" if ready else "blocked"
    used = [item["receipt"] for item in findings if item["receipt"]]
    if args.json:
        print(
            json.dumps(
                {
                    "decision": decision,
                    "board": board,
                    "task": task,
                    "commit": commit,
                    "required": list(required),
                    "presets": findings,
                    "receipts": used,
                    "rejected": blocking,
                    "dirs": report["dirs"],
                },
                sort_keys=True,
            )
        )
    else:
        print(f"decision {decision} for {board}/{task} at {commit}")
        for item in findings:
            suffix = f" {item['receipt']}" if item["receipt"] else ""
            print(f"  {item['preset']:32} {item['status']}{suffix}")
        for item in blocking:
            print(f"  rejected {item['path']} ({item['code']})")
        print("receipts " + (" ".join(used) if used else "<none>"))
    return 0 if ready else 1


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
    task = _resolve_task(args.task)
    profile = (args.profile or os.environ.get("HERMES_PROFILE") or "").strip()
    if not profile:
        raise ContractError("PROFILE_REQUIRED", "pass --profile or set HERMES_PROFILE")
    repo_root = Path(args.repo).expanduser() if args.repo else loaded.repo_root
    forbidden_roots = (
        (repo_root,) if repo_root.resolve() == loaded.repo_root.resolve() else (repo_root, loaded.repo_root)
    )
    key = _receipt_key(settings, forbidden_roots=forbidden_roots)
    commit = _git_field(repo_root, "HEAD")
    tree = _git_field(repo_root, "HEAD^{tree}")
    if not commit or not tree:
        raise ContractError("WORKTREE_MISSING", f"cannot read HEAD in {repo_root}")
    if _git_dirty(repo_root):
        raise ContractError("WORKTREE_DIRTY", f"{repo_root}: commit or clean uncommitted changes before verify")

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
        key=key,
        board=board,
        task=task,
        preset=preset.name,
        checks=(preset.name,),
        commit=commit,
        tree=tree,
        manifest_digest=_manifest_digest(manifest_path(board, root)),
        exit_code=result.exit_code,
        timed_out=result.timed_out,
        started=result.started,
        ended=result.ended,
        runner=profile,
    )
    path = evidence.write_receipt(settings.receipts_dir, receipt, evidence.sign(key, receipt))
    print(
        json.dumps(
            {
                "board": board,
                "task": task,
                "preset": preset.name,
                "commit": commit,
                "tree": tree,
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

    collect = subs.add_parser(
        "collect",
        help="verify signed receipts across the profiles' evidence dirs",
        description=(
            "Verify every receipt this host can see and report the ones that hold. Directories: each "
            "--evidence-dir, HERMES_EVIDENCE_DIR, <hermes_root>/profiles/<name>/evidence and, last, the "
            "verify runner's <state_dir>/receipts, which stays optional. All of them are read with the one "
            "host-shared key, so a receipt from another key fails as EVIDENCE_FOREIGN_KEY - a different "
            "failure from a tampered payload - and a v1 receipt is refused unless the legacy flag is passed."
        ),
        epilog=(
            "Legacy: a v1 receipt carries no builder.keyid, so its only check is the HMAC; pass "
            f"{evidence.LEGACY_FLAG} to accept one and only for evidence written before v2."
        ),
    )
    collect.add_argument("--board")
    collect.add_argument("--task")
    collect.add_argument("--head", help="only receipts for this commit")
    collect.add_argument("--evidence-dir", action="append", default=[], help="extra evidence dir (repeatable)")
    collect.add_argument("--allow-v1-receipt", action="store_true", help="accept pre-v2 receipts (HMAC only)")
    collect.add_argument("--json", action="store_true", help="machine-readable report")
    collect.set_defaults(handler=cmd_collect)

    review_run = subs.add_parser(
        "review-run",
        help="decide ready/blocked from a task's receipts",
        description=(
            "Print the review decision for one task at one commit plus the receipt paths it used. Every "
            "required preset needs a v2 receipt for that commit with exit code 0; a refused receipt that "
            "names this board and task blocks the decision. Required presets default to the board manifest's "
            "presets and can be narrowed with --require."
        ),
    )
    review_run.add_argument("--board")
    review_run.add_argument("--task")
    review_run.add_argument("--head", help="commit to review (default: HEAD of --repo)")
    review_run.add_argument("--repo", help="repo or worktree whose HEAD is reviewed")
    review_run.add_argument("--require", action="append", default=[], help="preset that must pass (repeatable)")
    review_run.add_argument("--evidence-dir", action="append", default=[], help="extra evidence dir (repeatable)")
    review_run.add_argument("--allow-v1-receipt", action="store_true", help="accept pre-v2 receipts (HMAC only)")
    review_run.add_argument("--json", action="store_true", help="machine-readable decision")
    review_run.set_defaults(handler=cmd_review_run)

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
