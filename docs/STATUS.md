# Implementation status

Verified state of the repository as of the `chore/dev-setup` branch. Re-run the
commands below instead of trusting these tables — they are a snapshot, not a
contract.

Verification snapshot: `make check` green (ruff check + ruff format --check +
47 tests), `make validate` green for all four modules. Local runtime: Python
3.14.4, ruff 0.17.0. CI targets 3.11 and 3.13 on `ubuntu-latest` and
`macos-latest`.

## Module matrix

| Module | Hook | CLI surface | Tests |
| --- | --- | --- | --- |
| `role-guard` | `pre_tool_call` | none | 21 |
| `worktree-gate` | none | `hermes gate …` (5 of 13 commands real) | 20 |
| `batch-integrate` | none | none (declared surface only) | 3 |
| `kanban-ops` | none | none (declared surface only) | 3 |

Total: 47 tests.

## `role-guard` — implemented

- Two tiers: `always_enforced` contract rules evaluated before the kill switch
  (env override, operator-only actions, board-title prefixes, control paths,
  protected reads, DB writes), then a declarative role tier.
- `policy.py` (395 lines) rule engine; `shell_parser.py` (262 lines) quote-aware
  splitting, comment stripping, argv extraction, write-redirect detection that
  ignores `2>&1` / `>/dev/null`.
- Everything host-specific comes from `config_schema` or a host-shared
  `<hermes_root>/role-guard.yaml`: `worker_profiles`, `operator_profiles`,
  `orchestrator_write_globs`, `scratch_roots`, `*_patterns`,
  `reviewer_allowed_runners`, `role_overrides`.

Known defect (tracked in ROADMAP M1): role identity is still literal profile
names inside `role_rules()` — `"builder"`, `"reviewer"`, `"scout"`, and
`{"builder", "reviewer"}` are compared directly against the profile name, and an
unrecognised profile falls back to write mode `rw`. A host whose profiles are
named anything else therefore gets no role enforcement, silently.

## `worktree-gate` — partially implemented

| Command | State |
| --- | --- |
| `doctor`, `keygen`, `check`, `verify`, `allowlist` | implemented |
| `prepare`, `heal`, `collect`, `review-run`, `migrate-presets`, `approve-merge`, `harvest-check`, `reclaim` | `NOT_IMPLEMENTED`, exit 2 |

Supporting modules present: `config.py` (host-wide state dir precedence
`HERMES_GATE_STATE_DIR` > shared yaml > `<hermes_root>/worktree-gate`),
`manifest.py` (board manifest validation, host-owned), `evidence.py`
(HMAC-SHA256 receipts written by the verification process), `errors.py`
(`ContractError` taxonomy).

Not implemented: worktree materialize/repair, the parallel-safe flock build
queue with `killpg`, the review harness port, operator TTY merge attestation,
safe reclaim, preset migration.

## `batch-integrate` — declared surface only

`__init__.py` (51 lines) plus 3 smoke tests. No runner, no PR metadata
derivation, no PR contract lint.

## `kanban-ops` — declared surface only

`__init__.py` (53 lines) plus 3 smoke tests. No read-only board stats, no stall
observer, no profile scaffolding, no bundled skills.

## Cross-cutting gaps

| Gap | State |
| --- | --- |
| `orchestration.json` v2 schema + overlay sub-schema | not in repo yet (`worktree-gate/worktree_gate/schema/` absent) |
| v1 → v2 manifest compatibility path | unverified |
| Overlay trust boundary (`PRESET_CONFLICT`, no `env_by_profile` in overlay) | not implemented |
| `fcntl.flock` cross-platform verification on CI | unverified (CI workflow exists, never ran — no remote yet) |
| Release: remote, tags, catalog entry with 40-hex `sha` pin | none |
| `AGENTS.md` (agent-facing conventions) | pointer to `docs/development/agent-contract.md` (`CONTRIBUTING.md` wins on conflict) |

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

Stub check:

```bash
grep -c NOT_IMPLEMENTED worktree-gate/worktree_gate/cli.py
```
