# kanban-ops

Optional module: board statistics, a stalled-card observer, profile scaffolding,
and the generic kanban skills.

Status: **manifest and CLI surface only.** `hermes flow observe` and
`hermes flow init` exit 2 with "not implemented in this build".

Design constraint: `observe` will be read-only. The local auto-repair paths
(`recover()`, `recover_pr_merged()` in `kanban_auto_recovery.py`) are deliberately
not part of this module; board state changes belong to a human or to
`worktree-gate heal`.
