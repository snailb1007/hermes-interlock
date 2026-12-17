# worktree-gate

One board manifest (`orchestration.json`), one host-wide verification lock, one
receipt store shared by every profile — and a human-only merge attestation.

Every command answers one question and refuses instead of guessing. A refusal
removes nothing, moves nothing and writes no receipt.

## Commands

| Command | What it does |
| --- | --- |
| `doctor` | resolved paths, key status, manifest health |
| `keygen` | create a 0600 HMAC key (never overwrites) |
| `check` | validate a board manifest and list its presets |
| `prepare` | materialize a task worktree from the manifest (idempotent) |
| `heal` | repair a missing or stale task worktree without discarding local work |
| `verify` | run one preset under the host-wide lock |
| `collect` | verify signed receipts across the profiles' evidence dirs |
| `review-run` | decide `ready` / `blocked` from a task's receipts |
| `migrate-presets` | convert a board's v1 presets (registry + string bodies) to v2 |
| `approve-merge` | human-only TTY merge attestation over a review-run receipt |
| `harvest-check` | check that the operator-approved merge is inside the target ref |
| `reclaim` | retire a finished worktree without discarding unmerged state |
| `allowlist` | **not implemented** — registered, raises `NOT_IMPLEMENTED`, exit 2 |

`allowlist` is the only registered command this build cannot run. It is listed
here so the surface is honest, not as a working feature.

## Worktrees: `prepare`, `heal`, `reclaim`

```bash
hermes gate prepare <task> [--board <slug>] [--repo <root>]
hermes gate heal    <task> [--board <slug>] [--repo <root>]
hermes gate reclaim [<task>] [--board <slug>] [--repo <root>] [--apply] [--json]
```

`prepare` materializes `<repo>/<worktree_dir>/<task>` on branch
`<branch_prefix><task>`; the layout comes from the board manifest, and without
one the Python defaults apply (`.worktrees`, `wt/`, `HEAD`), so no shell hook is
required. Re-running is idempotent: an existing registered worktree is left
unchanged, and a worktree whose directory was removed is re-attached to its
existing branch.

`heal` recreates a missing worktree or re-registers a stale one. Local work is
never discarded: a worktree with commits beyond the base ref is refused, and
uncommitted changes are left intact.

`reclaim` removes the checkout of a task whose branch is fully reachable from
the board's base ref and whose directory is clean. The branch itself is never
deleted, so nothing unmerged can be lost. Without `TASK` every directory under
`worktree_dir` is judged, and it is a dry run unless `--apply` is passed.
Refusals: `WORKTREE_DIRTY`, `WORKTREE_DIVERGED` (names the count),
`WORKTREE_INTERRUPTED` (directory on another branch), `WORKTREE_AMBIGUOUS` (not
a registered worktree).

## Verification: `verify`

```bash
hermes gate verify <preset> [--board <slug>] [--task <id>] [--repo <tree>]
                            [--profile <name>] [--functional-only]
```

One preset runs on the host-wide queue: one `flock` on `<state_dir>/verify.lock`,
not one per board, so every verify run serialises host-wide — two boards cannot
build at the same time. A `lock_free` preset still takes that host lock; the flag
only skips the per-preset concurrency guard (`<state_dir>/locks/<preset>.lock`).

The child environment is reduced to `SAFE_ENV`, the host's `extra_safe_env` and
the preset's `env_by_profile` allowlist, plus `HERMES_EVIDENCE_DIR`; agent tokens
and other secrets never reach the build. `timeout_seconds` (0 means none) sends
`SIGTERM` to the whole process group and `SIGKILL` after a grace period, and the
direct child is always reaped, so no orphan or zombie survives. `cleanup_hooks`
run after the preset under the same supervision. Both output streams are drained,
bounded and reported as `raw_output_paths`; the signed receipt is published
atomically (tmp + rename).

## Review evidence: `collect`, `review-run`

```bash
hermes gate collect    [--board <slug>] [--task <id>] [--head <sha>]
                       [--evidence-dir <dir> …] [--allow-v1-receipt] [--json]
hermes gate review-run [--board <slug>] [--task <id>] [--head <sha>] [--repo <tree>]
                       [--require <preset> …] [--evidence-dir <dir> …]
                       [--allow-v1-receipt] [--json]
```

`collect` verifies every receipt this host can see. Directories: each
`--evidence-dir`, `HERMES_EVIDENCE_DIR`, `<hermes_root>/profiles/<name>/evidence`
and, last, the verify runner's `<state_dir>/receipts`, which stays optional. All
of them are read with the one host-shared key, so a receipt from another key
fails as `EVIDENCE_FOREIGN_KEY` — a different failure from a tampered payload —
and a v1 receipt is refused unless `--allow-v1-receipt` is passed.

`review-run` prints the review decision for one task at one commit plus the
receipt paths it used. Every required preset needs a v2 receipt for that commit
with exit code 0; a refused receipt that names this board and task blocks the
decision. Required presets default to the board manifest's presets and can be
narrowed with `--require`. Its own decision is published as one more receipt
(`externalParameters.preset` `_review`, `verification_signal` `review-run`) so
the review is itself auditable.

## Merge attestation: `approve-merge`, `harvest-check`

```bash
hermes gate approve-merge <task> --receipt <file> [--board <slug>] [--repo <root>]
                                 [--allow-legacy-receipt] [--json]
hermes gate harvest-check <task> [--board <slug>] [--repo <root>]
                                 [--attestation <file>] [--json]
```

`approve-merge` is the only command that requires a human. The receipt must come
from `review-run` (its signed `verification_signal` must be `review-run`), must
be for this board and task, must record a ready decision (exit code 0), and must
attest the commit the task branch is actually at. It then prints a nonce on
`/dev/tty` and requires it typed back within `tty_approval_timeout_seconds`.
Nothing is signed: an attestation is human input, and receipts come from
verification. Refusals: `HERMES_KANBAN_TASK` set (an agent task cannot approve a
merge), no interactive TTY, a verify receipt (`RECEIPT_NOT_REVIEW`), a
pre-signal receipt without `--allow-legacy-receipt` (`EVIDENCE_SIGNAL_MISSING`),
or a drifted head (`HEAD_DRIFT`, which names both commits).

`harvest-check` answers one read-only question: is the approved commit an
ancestor of the board's configured target ref (the manifest `base_ref`)? The
verdict comes from `git merge-base --is-ancestor`; a card's `branch_name` is
never consulted, because a card field is a claim and ancestry is an observation.
A board without an `orchestration.json` is refused instead of being judged
against `HEAD`. Exit codes: `0` harvested, `3` not an ancestor (both sides are
named), `4` no readable attestation, `2` a usage or contract error. The only
write is one audit line in `<state_dir>/harvest.log`; the target ref is never
moved, fetched or checked out.

**Operational gap.** The default attestation path
`<state_dir>/attestations/<board>/<task>.json` is written by no command yet:
`approve-merge` prints its record and persists nothing. Until a writer lands,
the working path is to capture that printed record and pass it back as
`--attestation <file>`.

## Migration: `migrate-presets`

```bash
hermes gate migrate-presets [--board <slug>] [--from <registry>] [--dry-run] [--json]
```

Presets declared as bare strings become v2 objects, `schema_version` becomes 2,
and presets found only in the v1 registry `<hermes_root>/bin/verify-presets.conf`
(`name<TAB>command` per line) are added. Idempotent: a second run reports no
changes and writes nothing. The manifest is replaced only after the new bytes
validate. Refusals: a preset declared with different commands in the registry and
the manifest, a name declared twice in the registry (`PRESET_CONFLICT` naming
both paths), or an explicit `--from` that does not exist (`MANIFEST_MISSING`).
Nothing is written on a refusal.

## Housekeeping: `doctor`, `keygen`, `check`

```bash
hermes gate doctor  [--board <slug>]   # resolved paths, key status, manifest health
hermes gate keygen  [--out <path>]     # 0600 key, never overwrites
hermes gate check --board <slug>       # validate + materialize defaults, list presets
```

## Shared state, not profile state

`ctx.state.data_dir` is profile-scoped, so a lock or receipt store under it would
never be shared between the builder and the reviewer. Resolution order:

1. `HERMES_GATE_STATE_DIR`
2. `state_dir` in `<hermes_root>/worktree-gate.yaml`
3. `<hermes_root>/worktree-gate`

It is deliberately **not** under `cache/`: that directory is a worker scratch
root, and the store that judges workers must not be writable by them. Under it:
`verify.lock`, `locks/`, `receipts/`, `receipt.key`, `attestations/`,
`harvest.log`.

## Overlay trust boundary

A repo overlay can only set `command`, `workdir` (relative, no `..`) and
`timeout_seconds`. `env_by_profile`, `cleanup_hooks` and `lock_free` are host-only
(`OVERLAY_FORBIDDEN`), and a name that exists in both places fails closed with
`PRESET_CONFLICT` instead of silently shadowing. An overlay preset is therefore
always serial, and it can never redirect the target ref.

## Receipts: integrity, not authentication

HMAC-SHA256 detects corruption and accidental edits. An agent running as the
same OS user can read the key and sign its own receipt; only a separate OS UID
or the keychain gives real authentication. Receipts are produced by the
verification process itself — there is no public command that signs an arbitrary
verdict, and `keygen` refuses to overwrite an existing key. Receipt v2 names the
signing key in `builder.keyid`, so a receipt from another key fails as
`EVIDENCE_FOREIGN_KEY` rather than as a tamper.

## `pre_verify` hook

The plugin also registers one advisory hook. On every turn it reads the changed
paths and the current `HEAD`, looks for a signed receipt for that commit, and —
with `enforce: false` (the default) — writes one JSON shadow line per turn
instead of blocking. With `enforce: true` it returns the documented
`{"action": "continue"}` / `{"decision": "block"}` directive naming the missing
preset and the exact `hermes gate verify …` / `review-run` command. An
unreadable board, manifest, key or evidence directory degrades to a warning
line, never a block; only a tampered receipt (`RECEIPT_INVALID`) fails closed.

## Compatibility

`schema_version: 1` manifests still load (normalized to v2 in memory); the
deprecated `HERMES_REVIEW_EVIDENCE_KEY_FILE` is accepted as an alias for
`HERMES_GATE_EVIDENCE_KEY_FILE`.
