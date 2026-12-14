---
phase: quick-261214-x3l
plan: 01
subsystem: infra
tags: [github-actions, ci, workflows, ruff, pytest, macos, concurrency]

requires: []
provides:
  - "Ubuntu-only PR test matrix with deduplicated lint job and non-PR macOS test gate in .github/workflows/ci.yml"
  - "PR-canceling concurrency group in .github/workflows/ci.yml and .github/workflows/plugin-validate.yml"
affects: [ci, branch-protection]

actuals:
  tokens: 689
  tasks: 2
  commits: 2
  plan_head_before: ed411011872b17f18801997b49c599f994261b1e
  plan_head_after: 7afe22a96c2bc4a3e74da891de8c604cb7643c76

tech-stack:
  added: []
  patterns:
    - "PR-canceling GitHub Actions concurrency: cancel-in-progress gated on github.event_name == 'pull_request'"
    - "Single-runner lint job separating ruff check/format from Python version test matrix"
    - "Non-PR macOS verification via test-macos job gated on github.event_name != 'pull_request'"

key-files:
  created: []
  modified:
    - .github/workflows/ci.yml
    - .github/workflows/plugin-validate.yml

key-decisions:
  - "Gate macOS runner execution in ci.yml to push (main, dev), weekly Monday 03:00 UTC schedule, and workflow_dispatch instead of pull_request to eliminate PR runner queue waits while retaining APFS/flock/symlink coverage"
  - "Keep lint as a dedicated ubuntu-latest Python 3.13 job rather than repeating ruff check/format across every test matrix leg"
  - "Set cancel-in-progress: ${{ github.event_name == 'pull_request' }} in both workflows so superseded PR runs cancel without aborting post-merge, scheduled, or manual runs"

patterns-established:
  - "Workflow concurrency group ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }} with PR-only cancellation"

requirements-completed:
  - QUICK-CI-OPTIMIZATION

duration: 1min
completed: 2026-12-14
status: complete
---

# Quick Task 261214-x3l: Optimize CI/CD Workflows Summary

**Removed `macos-latest` from PR test matrices, deduplicated `ruff` into a single `lint` job, gated `test-macos` to non-PR runs, and added PR-canceling `concurrency` across both GitHub Actions workflows**

## Performance

- **Duration:** 1 min (45s)
- **Started:** 2026-12-14T16:52:26Z
- **Completed:** 2026-12-14T16:53:11Z
- **Tasks:** 2
- **Files modified:** 2

## Accomplishments
- Updated `.github/workflows/ci.yml` to trigger on `push` (`main`, `dev`), `pull_request`, weekly Monday `03:00` UTC `schedule` (`0 3 * * 1`), and `workflow_dispatch`.
- Added a dedicated `lint` job on `ubuntu-latest` (Python `3.13`) running `ruff check .` and `ruff format --check .` once, and narrowed the `test` matrix to `os: [ubuntu-latest]` and `python: ["3.11", "3.13"]` running only `python -m pytest` (preserving required check names `test (ubuntu-latest, 3.11)` and `test (ubuntu-latest, 3.13)`).
- Added a `test-macos` job (`runs-on: macos-latest`, Python `3.13`) gated with `if: github.event_name != 'pull_request'` so macOS runs on merges/pushes, weekly cron, and manual dispatch without blocking PRs.
- Added PR-canceling `concurrency` (`group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}`, `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`) to both `.github/workflows/ci.yml` and `.github/workflows/plugin-validate.yml` while preserving all 4 `validate (<subdir>)` jobs, `permissions: contents: read`, and all 40-char SHA-pinned `uses:` references.

## Task Commits

Each task was committed atomically:

1. **Task 1: Optimize ci.yml triggers, concurrency, lint deduplication, and macOS gating** - `daff75c` (`ci(workflows): optimize ci.yml lint, concurrency, and macos gating`)
2. **Task 2: Add PR-canceling concurrency to plugin-validate.yml and run full verification** - `7afe22a` (`ci(workflows): add PR-canceling concurrency to plugin-validate.yml`)

## Files Created/Modified
- `.github/workflows/ci.yml` - Updated triggers, added PR-canceling concurrency, separated `lint` job, narrowed `test` to `ubuntu-latest`, and added non-PR `test-macos` job with all SHA pins and explanatory comments intact.
- `.github/workflows/plugin-validate.yml` - Added PR-canceling `concurrency` block while preserving triggers, env, read-only permissions, 4-subdir matrix, and SHA pins.

## Decisions Made
- Preserved exact `test (ubuntu-latest, 3.11)`, `test (ubuntu-latest, 3.13)`, and `validate (<subdir>)` job names and omitted workflow-level path filters so branch-protection required checks never stall.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None.

## Verification

- YAML parse and structural assertions passed for `.github/workflows/ci.yml` (`ci.yml verified`) and `.github/workflows/plugin-validate.yml` (`plugin-validate.yml verified`).
- `make check` passed after all edits:
  - `python3 -m ruff check .` -> `All checks passed!`
  - `python3 -m ruff format --check .` -> `747 files already formatted`
  - `python3 -m pytest -q` -> `100%` (114 tests passed)

## Self-Check: PASSED

- `.github/workflows/ci.yml` exists and commit `daff75c` is an ancestor of `HEAD`.
- `.github/workflows/plugin-validate.yml` exists and commit `7afe22a` is an ancestor of `HEAD`.
- `.planning/quick/261214-x3l-optimize-ci-cd-workflows-remove-macos-fr/261214-x3l-SUMMARY.md` created on disk.

---
*Phase: quick-261214-x3l*
*Completed: 2026-12-14*
