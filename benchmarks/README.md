# benchmarks (dev-only)

Offline harnesses used while developing the suite; not shipped as plugins and not
installed by users.

Planned contents (not written yet): `orchestration_benchmark.py` (paired eval of
orchestration prompt/profile variants) and `profile_audit.py` (profile contract
checks). They stay out of the plugin directories so `hermes plugins validate`
never sees them.
