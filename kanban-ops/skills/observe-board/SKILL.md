---
name: observe-board
description: Read a Kanban board read-only and report stalled cards once per transition.
version: 1.0.0
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [kanban, observability, orchestration]
    related_skills: [scaffold-profiles]
---

# Observe a board without touching it

Use this skill when a board looks stuck and you need to know which cards stalled
without risking the database.

## Procedure

1. Take a snapshot of the board:

   ```bash
   hermes flow stats
   ```

   It opens the board SQLite file with `mode=ro` plus `PRAGMA query_only=ON`, so
   the command cannot change a row. A missing board prints a `no board` line and
   exits 0 — that is a normal answer, not an error.

2. Look for stalled cards:

   ```bash
   hermes flow observe --stall-seconds 900
   ```

   A card counts as stalled when it is `running` and its last heartbeat (or its
   start time when no heartbeat exists) is older than the threshold.

3. Read the report, not the raw query. `stalls: 1 new, 2 already reported` means
   the dedupe state is working: the observer reports a stall **once per
   transition**, so polling every five minutes does not spam the same card. A
   reclaim or restart is a new transition and is reported again.

4. Escalate to a human or to `hermes gate heal`. There is no repair path in this
   module by design — a card that stalls because a worker died is a fact about
   the board, not something an observer should fix.

## Diagnosis checklist

| Symptom | Meaning |
| --- | --- |
| card `running`, heartbeat older than threshold | worker died or was reclaimed; needs a human decision |
| card `blocked` with `block_kind` set | waiting on purpose; not a stall |
| `no board` line from `stats` | wrong `--db`/`HERMES_KANBAN_DB`, or no board on this host |

## Do not

- Do not treat the observer as a repair trigger; it only reports.
- Do not wipe the dedupe state to "refresh" a report — reset it only when you
  want the next poll to re-report every existing stall.
