# hermes-interlock

## What This Is

An interlock layer for Hermes agent fleets, shipped as four independent,
composable plugins: `role-guard` (a `pre_tool_call` policy that decides whether
the calling profile may write, where, and which commands it may run),
`worktree-gate` (board manifest, per-task worktrees, `flock`-serialized preset
verification, HMAC-SHA256 receipts, human-only merge attestation),
`batch-integrate` (optional ephemeral-worktree merges with conventional PR
metadata), and `kanban-ops` (read-only board statistics, stall observation,
profile scaffolding, bundled skills). It exists so that a machine does not run
because an agent asked it to.

## Core Value

No agent-authored claim counts as evidence. A milestone is done when a command,
re-run by someone who does not trust the agent, produces the recorded result.

## Requirements

### Validated

_(Inferred from `docs/STATUS.md`, which is the truth about what exists; the
snapshot describes commit `a491c0b` on `chore/dev-setup`.)_

- ✓ Monorepo of four independently installable plugins with MIT license, CI
  matrix (ubuntu + macos, py3.11/3.13), `make check` and `make validate` — M0
- ✓ `role-guard` two-tier policy engine: `always_enforced` contract rules
  evaluated before the kill switch, then a declarative role tier
- ✓ `role-guard` quote-aware shell parser: quote-aware splitting, comment
  stripping, argv extraction, write-redirect detection that ignores `2>&1`
- ✓ `role-guard` host-shared `<hermes_root>/role-guard.yaml` for
  `worker_profiles`, `operator_profiles`, `orchestrator_write_globs`,
  `scratch_roots`, `*_patterns`, `reviewer_allowed_runners`, `role_overrides`
- ✓ `role-guard` `pre_tool_call` registration with fail-closed block semantics
  (verified against host `hermes_cli/plugins.py` in `docs/research/001` §2)
- ✓ `worktree-gate` `doctor`, `keygen`, `check`, `verify`, `allowlist`
- ✓ `worktree-gate` supporting modules: `config.py` (state-dir precedence),
  `manifest.py` (host-owned board manifest validation), `evidence.py`
  (receipts written only by the verification process), `errors.py`
- ✓ README disclosure + honest threat model; `CONTRIBUTING.md` and
  `docs/development/agent-contract.md` as the developer contract; 47 tests

### Active

- [ ] `role-guard` becomes host-agnostic: role identity stops being a literal
      profile name, and an unmapped profile fails closed
- [ ] `worktree-gate` completes its command surface: no command returns
      `NOT_IMPLEMENTED`
- [ ] `batch-integrate` reaches a working runner, PR metadata derivation, and PR
      contract lint
- [ ] `kanban-ops` reaches read-only board stats, stall observer, generic
      profile scaffolding, and bundled skills
- [ ] First tagged release per module with a catalog entry pinned to a 40-hex
      `sha`

### Out of Scope

- Patching `hermes-agent` — the whole suite is plugins, hooks, `HERMES_*` env,
  `hermes kanban`, and board SQLite opened `mode=ro`; a core patch would make
  the suite uninstallable and unverifiable against a released version
- Container / microVM sandboxes (Docker Sandboxes, Codex cloud tasks) — they
  need a runtime outside the stdlib surface and do not change the same-UID
  threat model this repo discloses instead of hiding
- Hosted attestation services (Sigstore/Fulcio/Rekor, GitHub artifact
  attestations) — hosted identity cannot close the same-UID key gap, so
  adopting one would convert an honest limitation into a false claim
- Provider reasoning knobs (`thinking.budget_tokens`, `reasoning.effort`,
  `thinkingBudget`/`thinkingLevel`) — unreachable without a core patch, spelled
  differently per provider version; per-role depth belongs in scaffolded profile
  `config.yaml` (M4)
- Chain-of-thought capture or self-evaluation as evidence — the same model
  proposing and approving is the pattern this repo replaces, and returned
  reasoning is a summary that may be omitted or redacted
- A new "orchestrator" module — modules must stay independent and may not
  import one another's internals
- `gsd-core` bridging, memory-hub (`qmd` / `tdai-memory`), and personal
  benchmark scripts — those stay in the author's own setup and interact through
  a target repo's `AGENTS.md`, not through this suite

## Context

- **Brownfield.** M0 is complete; the four module skeletons, tests, CI and docs
  exist. The codebase map lives in `README.md` (module table + disclosure),
  `docs/STATUS.md` (per-module implementation truth), `CONTRIBUTING.md` (rules),
  and `docs/development/agent-contract.md` (how an agent works here).
- **Two research notes already settle the design.** `docs/research/001-role-policy-model.md`
  chose the M1 model (Kubernetes/Cedar subject→role binding, deny-by-default,
  fail-closed on unusable policy input) from primary sources and lists the host
  behaviour that constrains it — notably that a raising `pre_tool_call` callback
  is skipped (fail-open) and that `config_schema` can never fail a load.
  `docs/research/002-oss-orchestration-and-thinking.md` surveyed OSS agent
  setups, refused what the constraints forbid, and produced proposals P1–P5 that
  this roadmap folds into M2 (P1 receipt gate at `pre_verify`, P2 receipt v2
  field names), M3 (P3 evidence block in PR metadata) and M4 (P4 `AGENTS.md`
  template + SOUL/skill split, P5 bounded verification contract section).
- **Enforcement budget is small and known.** One `pre_tool_call` hook with a
  30 s callback budget, one bounded `pre_verify` stop directive, plus
  `register_*` surfaces. Everything else — `AGENTS.md`, `SOUL.md`, skills — is
  context, not enforcement. Design decisions therefore live in hooks and tests,
  not in prose shipped to the host.
- **The suite is defense-in-depth inside one OS UID.** Receipts prove integrity
  (corruption, accidental edit), not authenticity: an agent that can read the
  key can sign its own receipt. Every document that mentions receipts says so.
- **Known defects carried into v1:** `role-guard/policy.py` compares profile
  names to literals (`"builder"`, `"reviewer"`, `"scout"`,
  `{"builder","reviewer"}`) and falls back to `mode="rw"` for an unrecognised
  profile, so a host with differently named profiles silently loses role
  enforcement; eight `worktree-gate` commands are `NOT_IMPLEMENTED` stubs.
- **Environment:** Python 3.14.4 local, CI targets 3.11 and 3.13; `ruff`
  line-length 120, rules `E,F,W,I,UP,B`; runtime code stdlib-only, tests
  `pytest` only; no network and no `sleep` in tests.

## Constraints

- **Architecture — zero core edits.** Extend Hermes only through plugin hooks
  (`pre_tool_call`, `pre_verify`), `ctx.register_cli_command()`,
  `ctx.register_skill()`, `ctx.register_system_prompt_section()`, the
  `HERMES_*` environment, the `hermes kanban` CLI, and board SQLite opened
  `mode=ro` with `PRAGMA query_only=ON` (`CONTRIBUTING.md:8-12`).
- **Portability — zero personal hardcode.** No absolute home path, board slug,
  project name, profile name or private preset name in logic. Host values live
  in `orchestration.json` or `<hermes_root>/<module>.yaml`
  (`CONTRIBUTING.md:13-15`).
- **Module independence.** `role-guard` must work without `worktree-gate`; no
  module may import another module's internals (`CONTRIBUTING.md:17-18`).
- **Runtime — stdlib only, Python 3.11+.** No runtime dependency may be added to
  satisfy a design; `pytest` and `ruff` are the only dev dependencies.
- **Security honesty.** Receipts are produced only by the verification process;
  no command may sign an arbitrary verdict; `keygen` refuses to overwrite an
  existing key; the README threat model stays honest rather than aspirational.
- **Truth discipline.** `docs/STATUS.md` and `docs/ROADMAP.md` are the truth
  about what exists and what is planned; a contract change updates the module
  README and `docs/STATUS.md` in the same PR. A stub is never described as done.
- **History.** Never commit to `main` or `dev`; branch `feat/`, `fix/`,
  `chore/`, `docs/`; one logical change per PR with the failure mode it closes
  named in the body.

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| `.planning/` is the GSD execution layer; `docs/ROADMAP.md` stays the milestone-level plan of record | `docs/development/agent-contract.md` §4 already declares `docs/STATUS.md` + `docs/ROADMAP.md` the truth; two roadmaps that disagree are worse than one. Phases map 1:1 to M1–M5 so neither document forks | — Pending |
| Skip `/gsd-map-codebase`; treat `README.md` + `docs/STATUS.md` + `docs/research/*` as the codebase map | Those files already state per-module implemented-vs-stub state with file:line evidence; a generated map would be a second, less precise source | — Pending |
| v1 scope = M1–M5 with research-002 proposals P1–P5 folded into M2/M3/M4 | The milestones are already independently releasable and carry re-runnable acceptance criteria; P1–P5 were ranked in `docs/research/002` §6 and belong to the module that owns their evidence | — Pending |
| Project mode = MVP (vertical slices, one per milestone) | Each milestone ships an independently usable capability end-to-end ("installs, does its job, is verified"), which is what README install lines promise | — Pending |
| Skip the project-level research step; the per-phase researcher stays enabled | `docs/research/001` and `002` already answer stack/features/architecture/pitfalls from primary sources; re-running a generic four-agent survey would duplicate them and risk contradicting the repo's own constraints | — Pending |
| No GSD-generated block in `AGENTS.md`; write a short pointer to `docs/development/agent-contract.md` | The contract file states `AGENTS.md` must be a short pointer, not a second copy; `gsd generate-claude-md` leaves a hand-crafted file untouched by design | — Pending |
| `model_profile = inherit` | The active runtime (Hermes via the configured provider) has no Claude tier aliases; init reported Claude model ids that do not exist on this provider, and `inherit` is the documented choice for non-Claude runtimes | — Pending |
| No GSD PR-body sections (`ship.pr_body_sections: []`) | `.github/pull_request_template.md` and `CONTRIBUTING.md` already fix what a PR body must contain; appending an agile-PRD skeleton would contradict them | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-12-12 after initialization*
