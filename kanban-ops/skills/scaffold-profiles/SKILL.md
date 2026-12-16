---
name: scaffold-profiles
description: Scaffold role SOUL files and a plan-first project contract without overwriting.
version: 1.0.0
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [kanban, scaffolding, orchestration, roles]
    related_skills: [observe-board]
---

# Scaffold worker profiles and a project contract

Use this skill when a host has profiles but no role contracts, or a project has
no agent-facing contract yet.

## What gets written

| Path | Contents |
| --- | --- |
| `<hermes_root>/.agents/<role>/SOUL.md` | one generic role contract per role |
| `<hermes_root>/.agents/<role>/role-guard.fragment.yaml` | per-role `roles.<role>` fragment to merge into `<hermes_root>/role-guard.yaml` |
| `AGENTS.md` in the project root | the plan-first contract for that project |

Nothing else. The scaffolding deliberately never writes a profile
`config.yaml`, a `plugins/` directory, or any file that already exists.

## Procedure

1. Preview the roles you want and run the scaffold:

   ```bash
   hermes flow init --roles builder reviewer --project . --base-branch main --verify-command "make check"
   ```

   Omit `--roles` to scaffold all four (`builder`, `orchestrator`, `reviewer`,
   `scout`). An unknown role name fails before anything touches the disk, so a
   typo can never leave a half-built tree.

2. Confirm idempotency before trusting it: run the command twice. The second run
   reports `kept:` for every file and writes nothing, so the tree stays
   byte-identical and an operator's edits survive.

3. Wire the host to the roles it scaffolds — the role-to-profile mapping lives in
   the host policy config, not in this module. Scaffolding emits the contract the
   policy describes; it does not enable the policy.

4. Check the contract before handing it to a project: it must name the base
   branch, the verify command, and the no-push rule for builders.

## Do not

- Do not rename the emitted contract after scaffolding; `AGENTS.md` is the only
  portable name other tools read.
- Do not hand-edit a generated `SOUL.md` into project-specific advice; keep role
  contracts generic and put project facts in the project contract.
