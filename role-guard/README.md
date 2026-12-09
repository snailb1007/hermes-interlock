# role-guard

`pre_tool_call` policy for multi-profile Hermes hosts. Two tiers:

1. **always_enforced** — runs before the kill switch, for every profile
   (including operator profiles): operator-only gate subcommands, guarded env
   overrides (`HERMES_*`, `*_GUARD_DISABLE`, `VERIFY_PRESETS_FILE`), direct
   board-database writes, contract/evidence/gate-code writes, gated task titles,
   the workspace boundary, and the reviewer runner allowlist.
2. **role policy** — declarative per profile (`orchestrator` docs-only, `scout`
   scratch-only, `reviewer` read-only, `builder` no-push), disabled by
   `ROLE_GUARD_DISABLE` / `FLOW_GUARD_DISABLE`.

`shell_parser.py` keeps reads from looking like writes: `2>&1`, `>&2` and
`>/dev/null` are not writes, `sed -n` reads, only `sed -i` writes, and only the
destination of `cp`/`mv` counts.

Operator profiles keep the full `_CONTROL_REF` exemption on purpose: an operator
session has to be able to edit `~/.hermes` (skills, plugins, config). Only the
contract tier applies to it.

This is defense-in-depth, not a sandbox. A process in the same OS UID can reach
the same files another way; use OS permissions when that matters.
