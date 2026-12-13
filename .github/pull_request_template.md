## What changed

<!-- One logical change. Name the module(s) and the public surface it touches
     (CLI flags, manifest keys, hook output, config keys). -->

## Why

<!-- The failure mode this closes, or the capability it adds. -->

## How it was verified

<!-- Real commands and what they printed. Not "tests pass" — paste the target
     and the count, e.g.:

     $ make check
     47 passed
     $ make validate
     role-guard: Validation passed.
-->

## Contract / manifest impact

- [ ] No public contract change
- [ ] CLI or config keys changed (documented in the module README)
- [ ] `plugin.yaml` changed — `make validate` run and green
- [ ] `docs/STATUS.md` / `docs/ROADMAP.md` updated to match reality

## Checklist

- [ ] No personal paths, board slugs, project names, or profile names in logic
- [ ] No new runtime dependency (or justified below)
- [ ] No narrating comments; docstrings only where the contract needs them (`docs/development/agent-contract.md` §3)
- [ ] Bypass/security fix comes with a regression test
- [ ] Commit subject is imperative and <= 72 chars
