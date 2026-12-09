# hermes-interlock

An interlock for Hermes agent fleets: a machine must not run because an agent
asked it to. Role contracts, worktree isolation, serialized verification, and
review evidence a human can audit — installed as separate, composable plugins.

| Module | What it does |
| --- | --- |
| `role-guard` | `pre_tool_call` policy: contract/evidence/control protections that no profile can bypass, plus declarative per-profile write, shell, and worktree rules. |
| `worktree-gate` | Board manifest, task worktrees, flock-serialized preset verification, HMAC-SHA256 review receipts, human-only TTY merge attestation. |
| `batch-integrate` | Optional: merge card branches in an ephemeral worktree, derive conventional PR metadata, lint the PR contract. |
| `kanban-ops` | Optional: read-only board statistics, stall observer (`hermes flow observe`), profile scaffolding, bundled workflow skills. |

Nothing here patches `hermes-agent`. Kanban is read through SQLite read-only
(`mode=ro`, `PRAGMA query_only=ON`), the `hermes kanban` CLI, and the
`HERMES_KANBAN_*` environment the gateway already exports.

## Install

Each module is a separate plugin directory in this monorepo:

```bash
hermes plugins install <owner>/hermes-interlock#role-guard
hermes plugins install <owner>/hermes-interlock#worktree-gate
hermes plugins enable role-guard worktree-gate
```

Plugins install disabled; `hermes plugins enable` is required before a hook or
CLI command becomes active. Multi-profile hosts should run `hermes flow init`
(kanban-ops) so every worker profile gets the symlink, the enable flag, and one
shared config file instead of five drifting copies.

## Disclosure (what these plugins actually do)

- `role-guard` blocks tool calls by regex against declared configuration. It is
  defense-in-depth, not a sandbox: a process in the same OS UID can still reach
  the same files by another path.
- `worktree-gate` **runs shell commands** declared in `orchestration.json`
  (host-owned) and, when `allow_repo_overlay` is explicitly enabled, in a
  restricted `.hermes/presets/<board>.json` overlay from the base commit. It
  creates/removes `git worktree`s and writes verification logs plus
  HMAC-SHA256 receipts under a host-shared state directory.
- `batch-integrate` merges branches in a temporary worktree, pushes branches,
  and calls the `gh` CLI to open PRs.
- `kanban-ops` only reads board SQLite; `hermes flow observe` is read-only by
  design (the local auto-repair path is intentionally not shipped).

## Threat model (read before trusting receipts)

`worktree-gate` receipts are HMAC-SHA256 over the recorded verification result.
If the key file is readable by the same OS user that runs the agent, the MAC
proves **integrity only**: it detects corruption and accidental edits, not a
hostile agent, which could read the key and sign its own receipt. Real
authentication needs a separate OS UID or the OS keychain. `role-guard`'s
`protected_read_patterns` (which always includes the configured key path) only
raises the cost of a lazy read; it is not a boundary.

Receipts are only ever produced by the verification process itself. There is no
public command that signs an arbitrary verdict, and `keygen` refuses to
overwrite an existing key.

## Development

```bash
python3 -m pytest -q          # unit tests for every module
ruff check .
hermes plugins validate ./role-guard
```

CI runs the test suite on `ubuntu-latest` and `macos-latest`; catalog admission
(`hermes plugins validate`) runs per subdirectory.

## License

MIT — see [LICENSE](LICENSE).
