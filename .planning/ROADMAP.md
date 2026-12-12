# Roadmap: hermes-interlock

## Overview

This roadmap takes an M0 monorepo — four plugin skeletons, 47 tests, CI, and an honest threat model — to a first release where each of the four modules is independently installable and does its advertised job. Phase 1 makes `role-guard` host-agnostic so role enforcement stops depending on the author's profile names. Phase 2 completes the `worktree-gate` command surface, including cross-profile signed receipts and the verify gate. Phase 3 turns `batch-integrate` from a declared CLI surface into a runner that merges card branches in an ephemeral worktree, derives PR metadata from the commits, and lints the PR contract. Phase 4 makes `kanban-ops` deliver read-only board stats, a stall observer, profile scaffolding, and bundled skills. Phase 5 releases: tagged modules, catalog entries pinned to a 40-hex `sha`, and install lines that name the real owner. Phases map 1:1 to milestones M1–M5 of `docs/ROADMAP.md`, which stays the milestone-level plan of record.

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [ ] **Phase 1: role-guard host-agnostic** - Role identity comes from a `roles` config block, and an unmapped profile fails closed instead of defaulting to write access.
- [ ] **Phase 2: worktree-gate command surface** - `prepare`, `heal`, `collect`, `review-run`, `approve-merge`, `harvest-check`, `migrate-presets` and `reclaim` stop being `NOT_IMPLEMENTED`, with flock-serialized verification and receipts no one else can sign.
- [ ] **Phase 3: batch-integrate** - `hermes integrate` merges card branches in an ephemeral worktree, derives PR metadata from commits, and lints the PR contract before push and review.
- [ ] **Phase 4: kanban-ops** - Read-only board stats, a stall observer with dedupe and no repair path, generic profile scaffolding, bundled skills, and a bounded verification contract section.
- [ ] **Phase 5: Release** - Remote repository with protected `main`, a tag per module, catalog entries pinned to a 40-hex `sha`, and install lines that name the real owner.

## Phase Details

### Phase 1: role-guard host-agnostic
**Goal:** A host whose profiles are named anything at all gets the same role enforcement, and a caller that maps to no role is denied rather than silently granted write access.
**Mode:** mvp
**Depends on:** Nothing (first phase)
**Requirements:** POLICY-01, POLICY-02, POLICY-03, POLICY-04, POLICY-05, POLICY-06, POLICY-07, POLICY-08, POLICY-09
**Success Criteria** (what must be TRUE):
  1. Running the decision matrix with every profile renamed (`builder`→`worker-a`, `reviewer`→`checker`, `scout`→`scout-b`) produces the same decisions as with the default names (test), and no permission branch compares a profile to a string literal — `grep -nE 'profile (==|!=) "|profile in \{"' role-guard/policy.py` returns nothing.
  2. A profile in `worker_profiles` that maps to no role is denied on its first write attempt with code `UNMAPPED_PROFILE`, and the block message names the profile and the config path that fixes it.
  3. With the reviewer role mapped to a profile named `checker`, `write_file` is denied and read tools are allowed for that profile.
  4. An operator profile is unaffected by role mapping: only the `always_enforced` contract tier applies to it.
  5. `make check` and `make validate` exit 0.
**Plans:** 4 plans

Plans:
- [ ] 01-01: Add the `roles` config block and a loader that reports unknown or malformed role entries
- [ ] 01-02: Resolve role once per call through `role_of(profile)` and remove every profile-name literal from the decision path
- [ ] 01-03: Deny unmapped callers with `UNMAPPED_PROFILE` and restrict `role_overrides` to tightening with `OVERRIDE_WIDENS`
- [ ] 01-04: Compile legacy config into the v2 role model with a deprecation warning, block on `CONFIG_INVALID`, keep last-known-good on failed reload, and make a raising callback block

### Phase 2: worktree-gate command surface
**Goal:** Every `hermes gate` subcommand does real work, two profiles can verify the same board without interleaving, and a receipt exists only for a verdict the verification process itself observed.
**Mode:** mvp
**Depends on:** Phase 1
**Requirements:** GATE-01, GATE-02, GATE-03, GATE-04, GATE-05, GATE-06, GATE-07, GATE-08, GATE-09, EVID-01, EVID-02, EVID-03, EVID-04, EVID-05, EVID-06, EVID-07, EVID-08
**Success Criteria** (what must be TRUE):
  1. Each of the eight previously stubbed subcommands (`prepare`, `heal`, `collect`, `review-run`, `migrate-presets`, `approve-merge`, `harvest-check`, `reclaim`) runs instead of raising `NOT_IMPLEMENTED`, and no parser in `cli.py` still binds a subcommand to `_not_implemented` (test asserts all eight).
  2. Two profiles verifying the same board serialize on one host-wide `fcntl.flock` lock, both complete, and `gate verify` accepts both receipts (test).
  3. An overlay that sets `env_by_profile` is rejected, and a preset that conflicts with the base preset yields `PRESET_CONFLICT` (tests).
  4. A test asserts the signing path is unreachable outside `verify`, `collect` and `review-run`, so no command can mint a receipt for an unobserved verdict.
  5. `make check` exits 0 with at least eight new `worktree-gate` tests (one per implemented subcommand), and `.github/workflows/ci.yml` still runs `ruff check`, `ruff format --check` and `pytest` on `ubuntu-latest` and `macos-latest`.
**Plans:** 6 plans

Plans:
- [ ] 02-01: Board manifest v2 schema and overlay v2 sub-schema, with v1 manifests normalized in memory and `PRESET_CONFLICT` enforced
- [ ] 02-02: `gate prepare` and `gate heal` materialize and repair a task worktree from the board manifest
- [ ] 02-03: `gate verify` hardening — flock build queue, filtered environment, new process session with process-group kill on timeout, log capture, `timeout_seconds`, `lock_free`, `cleanup_hooks`
- [ ] 02-04: `gate collect` and `gate review-run` write cross-profile receipts with no profile-scoped state directory and the receipt v2 fields
- [ ] 02-05: `gate approve-merge` operator TTY nonce attestation and `gate harvest-check` receipt requirement, both refusing when `HERMES_KANBAN_TASK` is set
- [ ] 02-06: `gate migrate-presets` and `gate reclaim`, plus the `pre_verify` receipt gate and verify nudge

### Phase 3: batch-integrate
**Goal:** `hermes integrate` takes card branches to a verifiable merge and a PR that claims only what the commits and receipts support.
**Mode:** mvp
**Depends on:** Phase 2
**Requirements:** INTEG-01, INTEG-02, INTEG-03, INTEG-04, INTEG-05
**Success Criteria** (what must be TRUE):
  1. `hermes integrate run` merges card branches in an ephemeral `tempfile.mkdtemp` worktree, runs the verification preset, and leaves no worktree behind (test asserts the temp path is gone).
  2. `hermes integrate pr-metadata` produces a conventional title and a factual body derived from the commit subjects, with no claim the commits do not support.
  3. `hermes integrate pr-check` rejects a non-conventional title and a body missing required sections, both before push and before review.
  4. No `gh` invocation occurs unless the explicit opt-in flag is passed (test asserts zero subprocess calls without the flag).
  5. A generated PR body carries an evidence block naming the command, the head, and the exit code taken from receipts.
**Plans:** 5 plans

Plans:
- [ ] 03-01: `runner.py` merges card branches in an ephemeral worktree, runs the preset, and cleans up
- [ ] 03-02: `pr_metadata.py` derives a conventional title and a factual body from the commits
- [ ] 03-03: Evidence block in the generated PR body built from receipts: command, head, exit code
- [ ] 03-04: `pr_check.py` lints title and body against the contract before push and before review
- [ ] 03-05: Explicit opt-in gate for every `gh` call, with PR creation disabled by default

### Phase 4: kanban-ops
**Goal:** A host can read its board without risking it, see which cards stalled, and scaffold generic agent profiles and skills without writing anything it is not allowed to write.
**Mode:** mvp
**Depends on:** Phase 3
**Requirements:** OPS-01, OPS-02, OPS-03, OPS-04, OPS-05, OPS-06
**Success Criteria** (what must be TRUE):
  1. Board stats print a snapshot with the board SQLite opened `mode=ro` and `PRAGMA query_only=ON` (test asserts the connection string and pragma).
  2. `hermes flow observe` reports a stalled card once, dedupes the repeat on a second run, and leaves board file mtime and content unchanged.
  3. `hermes flow init` in an empty temp dir writes only role `SOUL.md`, config fragments, skills and a missing `AGENTS.md`, and leaves `plugins/`, an existing `AGENTS.md`, and `config.yaml` untouched (test).
  4. Scaffolded profile content contains no project-specific name, board slug, or absolute home path (test greps the generated tree).
  5. Bundled skills register through `ctx.register_skill()` and a verification contract section of at most 4,000 characters registers through `ctx.register_system_prompt_section()`.
**Plans:** 6 plans

Plans:
- [ ] 04-01: `board_stats.py` read-only SQLite snapshot with `mode=ro` and `query_only=ON`
- [ ] 04-02: `observer.py` read-only stall and symptom detection with report dedupe and no repair path
- [ ] 04-03: `scaffold.py` plus templates for generic orchestrator/builder/reviewer/scout `SOUL.md` and config fragments
- [ ] 04-04: `hermes flow init` writes only allowed files and refuses `plugins/`, an existing `AGENTS.md`, and `config.yaml`
- [ ] 04-05: Bundled skills registered through `ctx.register_skill()`, kept as procedures rather than policy
- [ ] 04-06: Bounded verification contract section registered through `ctx.register_system_prompt_section()`

### Phase 5: Release
**Goal:** Each module can be installed by someone who is not the author, and the catalog entry tells them exactly which commit they are installing.
**Mode:** mvp
**Depends on:** Phase 4
**Requirements:** SHIP-01, SHIP-02, SHIP-03, SHIP-04
**Success Criteria** (what must be TRUE):
  1. `git remote -v` names a remote, `main` is protected, and the repository rejects a direct push to `main` in favour of a pull request.
  2. `git tag -l 'v*'` lists a tag per module, and each tag matches the `version` field in that module's `plugin.yaml`.
  3. Each module's catalog entry pins a 40-hex `sha` equal to the tagged commit and its `capabilities` block matches what `register()` actually does.
  4. README install lines name the real owner and resolve to the tagged modules.
**Plans:** 4 plans

Plans:
- [ ] 05-01: Create the remote, protect `main`, and require pull requests
- [ ] 05-02: Tag and version each module in its `plugin.yaml`
- [ ] 05-03: Catalog entry per module with a pinned 40-hex `sha`, a truthful `capabilities` block, and a disclosure paragraph
- [ ] 05-04: Point README install lines at the real owner

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. role-guard host-agnostic | 0/4 | Not started | - |
| 2. worktree-gate command surface | 0/6 | Not started | - |
| 3. batch-integrate | 0/5 | Not started | - |
| 4. kanban-ops | 0/6 | Not started | - |
| 5. Release | 0/4 | Not started | - |
