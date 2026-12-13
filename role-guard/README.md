# role-guard

`pre_tool_call` policy for multi-profile Hermes hosts. Two tiers:

1. **always_enforced** — runs before the kill switch, for every profile
   (including operator profiles): operator-only gate subcommands, guarded env
   overrides (`HERMES_*`, `*_GUARD_DISABLE`, `VERIFY_PRESETS_FILE`), direct
   board-database writes, contract/evidence/gate-code writes, gated task titles,
   the workspace boundary, and any role's runner allowlist.
2. **role policy** — every profile is mapped to a role in config and the rules
   branch on the role, never on a profile name. Disabled by `ROLE_GUARD_DISABLE`
   / `FLOW_GUARD_DISABLE`.

## Roles come from config

```yaml
# <hermes_root>/role-guard.yaml  (or plugins.role-guard in config.yaml)
roles:
  orchestrator:
    profiles: ["orchestrator"]
    mode: docs_only
    write_globs: [".planning/**"]
    worktree_boundary: false
  scout:
    profiles: ["scout"]
    mode: rw
    scratch_only: true
    worktree_boundary: false
  builder:
    profiles: ["builder", "codex", "claude-code"]   # any host agent name
    mode: rw
  reviewer:
    profiles: ["reviewer", "checker"]
    mode: readonly
    allowed_runners:
      hermes-gate: ["verify", "collect", "review-run"]
      hermes: ["gate"]
operator_profiles: ["<your operator profile>"]
role_overrides:
  claude-code: {mode: readonly}     # tightening only
```

| key | values |
| --- | --- |
| `profiles` | profile names the host uses for this role (exactly one role each) |
| `mode` | `rw` (writes anywhere its boundary allows), `docs_only` (only `write_globs`), `readonly` (no writes, read-only git/shell) |
| `write_globs` | relative globs, required for `docs_only` |
| `scratch_only` | writes and shell `workdir` must stay under the scratch roots |
| `allow_push` | default `false`; `git push` needs an explicit opt-in |
| `worktree_boundary` | default `true`; writes and `workdir` stay inside `HERMES_KANBAN_WORKSPACE` |
| `allowed_runners` | `binary -> [subcommand...]`; when set, only those binaries run in a shell |

A profile that is neither in `operator_profiles` nor mapped to a role is denied
with `UNMAPPED_PROFILE` (fail closed, unaffected by the kill switch). A config
with neither `roles` nor the deprecated `worker_profiles` / `operator_profiles`
keys is a `CONFIG_INVALID` block on every tool call rather than an open gate.

`role_overrides` may only tighten: a `mode` wider than the role's, or
`allow_push: true` when the role does not allow pushing, is rejected at load
(`OVERRIDE_WIDENS`, blocks until the config is fixed).

`worker_profiles` / `operator_profiles` still work, but only when the host config
actually sets them: they compile into the built-in default mapping
(`orchestrator` docs-only, `scout` scratch-only, `builder` rw, `reviewer`
readonly + runner allowlist), and one deprecation warning is printed per process.
A config that sets neither them nor `roles` fails closed with `CONFIG_INVALID`
(the manifest declares no defaults, because the host returns a caller-supplied
default for every unset key). Names that are not one of those four land in an
implicit `worker` role (rw, no worktree boundary, no serena symbol mutators) —
that path exists only for migration and goes away two minor releases after the
roles block.

## Paths

`worker_control_patterns` and `protected_control_code_patterns` are anchored to
`{hermes_root}` — the host root, i.e. `HERMES_HOME` with a trailing
`/profiles/<name>` removed — plus an optional `/profiles/<name>` segment. Both
install layouts are therefore protected: `<root>/plugins/role-guard/policy.py`
and `HERMES_HOME=<root>/profiles/builder` with
`<root>/profiles/builder/plugins/role-guard/policy.py`, `config.yaml`, `SOUL.md`
or `bin/*`.

Gate code still means *host-installed* gate code: `~/…/plugins/worktree_gate/…`
is protected, `my-repo/worktree-gate/worktree_gate/cli.py` is not, so a module
can be developed in its own worktree while the guard is installed. Contract
files (`orchestration.json`, evidence dirs, `role-guard.yaml`,
`worktree-gate.yaml`) stay protected by name anywhere, except under scratch
roots and the current workspace.

`shell_parser.py` keeps reads from looking like writes: `2>&1`, `>&2` and
`>/dev/null` are not writes, `sed -n` reads, only `sed -i` writes, and only the
destination of `cp`/`mv` counts.

Operator profiles keep the full `_CONTROL_REF` exemption on purpose: an operator
session has to be able to edit `~/.hermes` (skills, plugins, config). Only the
contract tier applies to it.

This is defense-in-depth, not a sandbox. A process in the same OS UID can reach
the same files another way; use OS permissions when that matters.
