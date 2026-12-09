# worktree-gate

One board manifest (`orchestration.json`), one host-wide verification lock, one
receipt store shared by every profile — and a human-only merge attestation.

## Commands

Implemented in this build:

```bash
hermes gate doctor [--board <slug>]     # resolved paths, key status, manifest health
hermes gate keygen [--out <path>]       # 0600 key, never overwrites
hermes gate check --board <slug>        # validate + materialize defaults, list presets
```

Specified, not implemented yet (they raise `NOT_IMPLEMENTED` with exit 2):
`prepare`, `heal`, `verify`, `collect`, `review-run`, `allowlist`,
`migrate-presets`, `approve-merge`, `harvest-check`, `reclaim`.

## Shared state, not profile state

`ctx.state.data_dir` is profile-scoped, so a lock or receipt store under it would
never be shared between the builder and the reviewer. Resolution order:

1. `HERMES_GATE_STATE_DIR`
2. `state_dir` in `<hermes_root>/worktree-gate.yaml`
3. `<hermes_root>/worktree-gate`

It is deliberately **not** under `cache/`: that directory is a worker scratch
root, and the store that judges workers must not be writable by them.

## Overlay trust boundary

A repo overlay can only set `command`, `workdir` (relative, no `..`) and
`timeout_seconds`. `env_by_profile`, `cleanup_hooks` and `lock_free` are host-only
(`OVERLAY_FORBIDDEN`), and a name that exists in both places fails closed with
`PRESET_CONFLICT` instead of silently shadowing.

## Receipts: integrity, not authentication

HMAC-SHA256 detects corruption and accidental edits. An agent running as the
same OS user can read the key and sign its own receipt; only a separate OS UID
or the keychain gives real authentication. Receipts are produced by the
verification process itself — there is no public command that signs an arbitrary
verdict, and `keygen` refuses to overwrite an existing key.

## Compatibility

`schema_version: 1` manifests still load (normalized to v2 in memory);
`HERMES_REVIEW_EVIDENCE_KEY_FILE` is accepted as a deprecated alias for
`HERMES_GATE_EVIDENCE_KEY_FILE`.
