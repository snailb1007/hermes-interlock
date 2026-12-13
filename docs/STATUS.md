# Implementation status

Verified state of `wt/t_bc52f7f7`, the integration branch that merges M1–M4 over
`chore/dev-setup` @ `f30f5be`. Re-run the commands below instead of trusting
these tables — they are a snapshot, not a contract.

Verification snapshot: `make check` green (ruff check clean, `ruff format --check`
86 files, 323 tests), `make validate` green for all four modules. Local runtime:
Python 3.14.4, ruff 0.17.0. CI targets 3.11 and 3.13 on `ubuntu-latest` and
`macos-latest`; it has never run, because there is no git remote yet (M5).

## Module matrix

| Module | Hook | CLI surface | Tests |
| --- | --- | --- | --- |
| `role-guard` | `pre_tool_call` | none | 66 |
| `worktree-gate` | `pre_verify` (advisory) | `hermes gate …` — 12 of 13 commands real | 155 |
| `batch-integrate` | none | `hermes integrate run\|pr-metadata\|pr-check` | 43 |
| `kanban-ops` | none | `hermes flow stats\|observe\|init` | 59 |

Total: 323 tests.

## `role-guard` — implemented (M1 done)

- Two tiers: `always_enforced` contract rules evaluated before the kill switch
  (env override, operator-only actions, board-title prefixes, control paths,
  protected reads, DB writes), then a declarative role tier.
- Roles come from config: `roles.<role>.profiles` plus the mode that role
  implies. `role_of(profile)` resolves once per call and every decision branches
  on the compiled `Role`, never on a profile name; profile literals survive only
  in the default mapping that the deprecated `worker_profiles` /
  `operator_profiles` keys compile.
- Fail closed at load: neither `roles` nor the legacy keys is `CONFIG_INVALID`,
  and it blocks on the first tool call before the kill switch. A profile mapped
  to no role is `UNMAPPED_PROFILE`, also unkillable. `role_overrides` may only
  tighten; a widening override is `OVERRIDE_WIDENS` at load.
- Control patterns are anchored to the host root *and* one profile home
  (`{hermes_root}(?:/profiles/[^/]+)?`), so host-installed `plugins/`,
  `config.yaml`, `SOUL.md` and `bin/` stay protected while a builder can still
  edit this repository's own `worktree-gate/worktree_gate/*`.
- `policy.py` is the rule engine, `shell_parser.py` the quote-aware shell
  reader, `preverify`-independent: nothing here talks to the board.

## `worktree-gate` — implemented (M2 done)

| Command | State |
| --- | --- |
| `doctor`, `keygen`, `check` | implemented |
| `prepare`, `heal` | implemented (manifest layout, idempotent) |
| `verify` | implemented (host-wide `flock`, process-group kill, signed receipt) |
| `collect`, `review-run` | implemented (cross-profile receipts, `ready`/`blocked`) |
| `approve-merge`, `harvest-check` | implemented (TTY nonce; ancestry verdict) |
| `migrate-presets`, `reclaim` | implemented (v1 → v2, safe worktree retirement) |
| `allowlist` | **not implemented** — registered, raises `NOT_IMPLEMENTED` (exit 2) |

`allowlist` is the one exception to M2's "no command returns `NOT_IMPLEMENTED`"
criterion (ROADMAP:68); it is tracked separately and is described in
[`worktree-gate/README.md`](../worktree-gate/README.md) as not shipped rather
than as working.

Supporting modules: `config.py` (host-wide state dir precedence
`HERMES_GATE_STATE_DIR` > shared yaml > `<hermes_root>/worktree-gate`),
`manifest.py` (v2 board manifest + restricted overlay, v1 normalized in memory),
`worktrees.py` (materialize/heal/reclaim identity), `verify.py` (queue, safe
child env, supervision), `evidence.py` (HMAC-SHA256 receipt v2),
`harvest.py` (attestation → ancestry verdict), `preverify.py` (the `pre_verify`
hook), `errors.py` (`ContractError` taxonomy).

## `batch-integrate` — implemented (M3 done)

`runner.py` merges card branches in an ephemeral `tempfile.mkdtemp` worktree and
runs one preset there (`--keep` to inspect, `git merge --abort` and a `finally`
cleanup so sources are untouched). `pr_metadata.py` derives a conventional title
and a factual body, cites only self-verified v2 receipts matched on commit, and
labels the pre-receipt fallback; `gh pr create` runs only behind `--open-pr`.
`pr_check.py` lints the PR contract and re-checks the target branch's manifests
(`MANIFEST_STALE`). Stdlib only.

## `kanban-ops` — implemented (M4 done)

`board_stats.py` (read-only `mode=ro` + `PRAGMA query_only=ON` snapshot),
`observer.py` (reports each stall transition once through a dedupe state file),
`scaffold.py` (per-role `SOUL.md` + `role-guard.fragment.yaml`, plan-first
`AGENTS.md`), two bundled skills registered with `ctx.register_skill()`, and a
bounded (≤4000 char) verification-contract system-prompt section.

## Deliberately not shipped

`kanban-ops` has **no repair path**. The local auto-recovery code
(`recover()`, `recover_pr_merged()` in `kanban_auto_recovery.py`) is
deliberately not shipped: a stalled card is a fact to report, and board state
changes belong to a human or to `worktree-gate heal`. This is the ROADMAP M4
decision, restated in [`kanban-ops/README.md`](../kanban-ops/README.md), and no
command in this repository flips a card's state.

## Known gaps

| Gap | State |
| --- | --- |
| `hermes gate allowlist` | registered but raises `NOT_IMPLEMENTED`; open card, not part of M1–M4 |
| `harvest-check` default attestation path | `approve-merge` prints its record and persists nothing, so `<state_dir>/attestations/<board>/<task>.json` is written by no command yet; pass `--attestation <captured record>` |
| Verify preset for this repository | none registered in `<hermes_root>/bin/verify-presets.conf`; `make check` / `make validate` are the gate here |
| `fcntl.flock` on CI | unverified — the workflow exists but has never run (no remote) |
| Release: remote, tags, catalog entry with 40-hex `sha` | none (M5) |

## How to re-verify

```bash
make check                      # ruff check + ruff format --check + pytest
make validate                   # hermes plugins validate ./<module> × 4
git log --oneline --merges      # one merge commit per landed card
git log --oneline -1            # what this snapshot describes
```

Per-module test counts (the local `rtk-rewrite` tooling compresses interactive
pytest output, so count collected tests through a file):

```bash
for d in role-guard worktree-gate batch-integrate kanban-ops; do
  python3 -m pytest "$d/tests" --collect-only -q > "/tmp/c_$d.txt" 2>&1
  printf '%s: %s\n' "$d" "$(awk -F': ' '{s+=$2} END {print s}' "/tmp/c_$d.txt")"
done
```

Stub check — exactly one `NOT_IMPLEMENTED` handler is expected (`allowlist`):

```bash
grep -n "NOT_IMPLEMENTED" worktree-gate/worktree_gate/cli.py
```
