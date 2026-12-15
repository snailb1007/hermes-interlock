# Implementation status

Verified state of the `m2-harvest-check` branch. Re-run the commands below
instead of trusting these tables — they are a snapshot, not a contract.

Verification snapshot: `make check` green (`ruff check`, `ruff format --check`,
248 tests). CI targets Python 3.11 and 3.13 on `ubuntu-latest` and `macos-latest`.

## Module matrix

| Module | Hook | CLI surface | Tests |
| --- | --- | --- | --- |
| `role-guard` | `pre_tool_call` | none | 81 |
| `worktree-gate` | `pre_verify` (advisory) | `hermes gate …` (12 of 13 commands real) | 161 |
| `batch-integrate` | none | none (declared surface only) | 3 |
| `kanban-ops` | none | none (declared surface only) | 3 |

Total: 248 tests.

## `role-guard` — implemented (M1 done)

- Two tiers: `always_enforced` contract rules evaluated before the kill switch
  (env override, operator-only actions, board-title prefixes, control paths,
  protected reads, DB writes), then a declarative role tier.
- Roles come from config: `roles.<role>.profiles` plus the mode that role
  implies; `role_of(profile)` resolves once per call. Unknown profiles fail
  closed (`UNMAPPED_PROFILE`); widening `role_overrides` fail at load
  (`OVERRIDE_WIDENS`); control patterns anchor to `{hermes_root}` and
  `{hermes_root}/profiles/<name>`.
- `policy.py` rule engine; `shell_parser.py` quote-aware splitting, comment
  stripping, argv extraction, write-redirect detection that ignores `2>&1` /
  `>/dev/null`.

## `worktree-gate` — implemented (M2; `allowlist` still stubbed)

| Command | State |
| --- | --- |
| `doctor`, `keygen`, `check` | implemented |
| `prepare`, `heal` | implemented (manifest layout, idempotent) |
| `verify` | implemented (host-wide `flock`, process-group kill, signed receipt) |
| `collect`, `review-run` | implemented (cross-profile receipts, `ready`/`blocked`) |
| `approve-merge`, `harvest-check` | implemented (TTY nonce persisted under `attestations/`, ancestry verdict) |
| `migrate-presets`, `reclaim` | implemented (v1 → v2, safe worktree retirement) |
| `allowlist` | `NOT_IMPLEMENTED`, exit 2 |

Supporting modules present: `config.py` (host-wide state dir precedence
`HERMES_GATE_STATE_DIR` > shared yaml > `<hermes_root>/worktree-gate`),
`manifest.py` (v2 board manifest + restricted overlay, v1 normalized in memory),
`worktrees.py` (materialize/heal/reclaim identity), `verify.py` (queue, safe
child env, supervision), `evidence.py` (HMAC-SHA256 receipt v2),
`harvest.py` (attestation store + ancestry verdict), `preverify.py` (the
`pre_verify` hook), `errors.py` (`ContractError` taxonomy).

## `batch-integrate` — declared surface only

`__init__.py` (51 lines) plus 3 smoke tests. No runner, no PR metadata
derivation, no PR contract lint.

## `kanban-ops` — declared surface only

`__init__.py` (53 lines) plus 3 smoke tests. No read-only board stats, no stall
observer, no profile scaffolding, no bundled skills.

## Cross-cutting gaps

| Gap | State |
| --- | --- |
| `hermes gate allowlist` | registered, raises `NOT_IMPLEMENTED` (exit 2) |
| `batch-integrate` and `kanban-ops` | declared surface only on this branch |
| Release: tags, catalog entry with 40-hex `sha` pin | none |
| `AGENTS.md` (agent-facing conventions) | pending approval; rules live in `docs/development/agent-contract.md` |

## How to re-verify

```bash
make check                      # ruff check + ruff format --check + pytest
make validate                   # hermes plugins validate ./<module> × 4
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

Stub check — only `allowlist` raises `NOT_IMPLEMENTED`:

```bash
grep -c NOT_IMPLEMENTED worktree-gate/worktree_gate/cli.py
```
