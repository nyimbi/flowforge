# Release Readiness Dashboard

`make audit-2026-release-readiness-dashboard` prints a lightweight status table
for the local and external release gates. It does not build PyPI artifacts,
launch browsers, or require live Postgres. It is intended for pre-release triage
before running the heavier release gates.

The dashboard currently summarizes:

- cacheable `scripts/check_all.sh` phases (`make check-all-phases`)
- strict JTBD release lint on canonical bundles
- polish-copy sidecar review status
- PyPI shipping package discovery
- current PyPI artifact manifest presence
- external release evidence template presence
- external preflight blockers such as missing DOM baselines or live Postgres

Use JSON for automation:

```bash
uv run python scripts/audit_2026/release_readiness_dashboard.py --json
```

Use `--fail-on-blocked` when a CI job should fail on blocked readiness items
while still allowing advisory `warn` entries such as a not-yet-generated
publication manifest.
