# kanban-ops

Optional module: read-only board statistics, a stalled-card observer, role
scaffolding, and the bundled kanban skills.

Two hard rules govern everything here:

1. **The board is read-only.** Every connection goes through
   `sqlite3.connect("file:<board>?mode=ro", uri=True)` with
   `PRAGMA query_only=ON`, so a stats or observer run cannot change a row.
2. **There is no repair path.** The local auto-recovery code
   (`recover()`, `recover_pr_merged()` in `kanban_auto_recovery.py`) is
   deliberately not shipped: a stalled card is a fact to report, and board state
   changes belong to a human or to `worktree-gate heal`.

## Commands

| Command | What it does |
| --- | --- |
| `hermes flow stats [--db PATH]` | one snapshot: totals, counts per status and per assignee, open card ids |
| `hermes flow observe [--db PATH] [--state PATH] [--stall-seconds N]` | reports stalled cards, once per transition |
| `hermes flow init [--roles …] [--hermes-root PATH] [--project PATH] [--base-branch NAME] [--verify-command CMD]` | scaffolds role contracts and a plan-first project contract |

The board path resolves as `--db` > `HERMES_KANBAN_DB` >
`<hermes_root>/kanban/boards/<HERMES_KANBAN_BOARD>/kanban.db` > `<hermes_root>/kanban.db`.
A missing default board (or an empty database without a `tasks` table) is not an
error: `stats` and `observe` print a single `no board` line and exit 0. When
`HERMES_KANBAN_BOARD` names a board and its board-scoped DB is absent (and no
`--db`/`HERMES_KANBAN_DB` override was given), they print
`error: board database missing: <path>` and exit 1, so a cron observer fails
loudly instead of staying silent. A
corrupt/non-SQLite/locked board prints `unreadable board` and exits 1, and schema
drift (a `tasks` table missing expected columns) prints `schema mismatch` and
exits 1 — failing closed instead of going blind silently.

### Stall semantics

A card is stalled when it is `running` and
`COALESCE(last_heartbeat_at, started_at, created_at)` is older than
`--stall-seconds` (default 900). Reports are deduplicated in a state file
(`<hermes_root>/kanban-ops/observed.json` unless `--state` is given), keyed by
task plus a transition signature of `status|started_at|current_run_id`.

- One report per transition: polling every five minutes prints the stall once and
  then counts it under `already reported`.
- A reclaim or restart changes the signature, so the new stall is reported again.
- A card that leaves `running` has its state dropped, so a later stall is new.
- The state file is only rewritten when its content would change.

## Scaffolding

`hermes flow init` writes exactly these files and nothing else:

| Path | Contents |
| --- | --- |
| `<hermes_root>/.agents/orchestrator/SOUL.md` | orchestrator contract (`docs_only`) |
| `<hermes_root>/.agents/builder/SOUL.md` | builder contract (`rw`, never push, never merge) |
| `<hermes_root>/.agents/reviewer/SOUL.md` | reviewer contract (`readonly`) |
| `<hermes_root>/.agents/scout/SOUL.md` | scout contract (`scratch_only`) |
| `AGENTS.md` in the project root | plan-first project contract: base branch, verify command, role table, handoff rules |

Only the roles named by `--roles` are scaffolded; omitting the flag writes all
four. Each role also gets `role-guard.fragment.yaml` in its directory — its
`roles.<role>` entry (`profiles`, `mode`, `allow_push`, plus `write_globs` for
`orchestrator`, `scratch_only` for `scout`, and `allowed_runners` for
`reviewer`). Merging the `roles` mapping from each fragment into the host's
shared `role-guard.yaml` keeps every role without overwriting earlier ones. A
fragment is never a complete profile config, and `config.yaml` is never written.

Every generated file is generic — no project name, board slug, profile name, or
absolute home path.

### Idempotency rule

**An existing file is never overwritten.** `hermes flow init` writes a path only
when it does not exist yet, so:

- a second run is byte-identical to the first and reports `kept:` for every file;
- an operator's edit to a generated `SOUL.md`, `role-guard.fragment.yaml`, or
  `AGENTS.md` survives every rerun;
- validation happens before the first write, so an unknown role name (exit 2)
  leaves the target directories untouched — nothing is created on the way to
  failing.

It also never writes a profile `config.yaml`, a `plugins/` directory, or a
`.hermes.md`. The scaffold emits the contract a host policy describes; it does not
enable the policy.

### Why the contract template is not named `AGENTS.md`

`kanban-ops/templates/agents-md.md` is the template. A file named `AGENTS.md`
inside a plugin directory matches the host's protected-instruction gate (as does a
template named `SOUL.md`), and tooling that walks the tree would read generated
docs as live instructions. The rendered output is still written as `AGENTS.md` in
the target project — the only filename other tools read — and only when absent.

## Bundled skills

| Skill | Purpose |
| --- | --- |
| `observe-board` | how to snapshot a board and read stall reports without risking the board |
| `scaffold-profiles` | how to scaffold roles and a plan-first contract, and how to verify idempotency |

Both register through `ctx.register_skill()` in `register()` while
`auto_register_skills` is true (the default), so they resolve as
`kanban-ops:observe-board` and `kanban-ops:scaffold-profiles`. They stay
procedures: the policy lives in `role-guard`, never in a skill body.

## Configuration

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `auto_register_skills` | bool | `true` | register the bundled skills |
| `auto_register_contract` | bool | `true` | register the verification contract prompt section |

## Verification contract

`register()` also registers one system prompt section,
`kanban-ops.verification-contract`, through
`ctx.register_system_prompt_section()` with `max_chars=4000` (the shipped text is
~950 characters). It is static — a plain string, no callable, no task id, no board
path, no placeholder — so a session prompt cannot grow with board or card state.
Switching it off (`auto_register_contract: false`) leaves the skills and the CLI
untouched.

## Verification

```bash
python3 -m pytest kanban-ops/tests -q   # module tests
make check                              # lint + format check + every module's tests
make validate                           # hermes plugins validate ./kanban-ops
```

Every claim above is covered by a test: the read-only connection and pragma
(`tests/test_board_stats.py`), one-event-per-transition with an injected clock and
an unchanged board mtime (`tests/test_observer.py`), idempotent scaffolding and
empty-on-invalid-roles (`tests/test_scaffold.py`), and skill registration
(`tests/test_registration.py`).
