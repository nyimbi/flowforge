# Research: ops console and operator actions (M5)

## Sources

- RFC 6902 (JSON Patch) — https://datatracker.ietf.org/doc/html/rfc6902
- PostgreSQL `percentile_cont` — https://www.postgresql.org/docs/current/functions-aggregate.html

## Decision: `jsonpatch` for `edit-context`

`flowforge-fastapi` depends on `jsonpatch` (>=1.33) to apply RFC 6902 patches
to instance context. It is small, pure Python, and raises a typed error for
invalid pointers/operations that the router maps to HTTP 422.

Rejected: hand-rolled pointer walker (misses escaping and array semantics);
mutating the dict in place without a dry-run view (cannot compute before/after
SHA-256 safely).

## Decision: `percentile_cont(0.9)` for stuck detection

Per-bucket dwell is `dwell_seconds_sum / dwell_seconds_count`. The 90th
percentile over the last 7 days, grouped by `(def_key, state)`, is computed in
Postgres with `percentile_cont(0.9) WITHIN GROUP (ORDER BY ...)`; SQLite test
fixtures use an equivalent linear-interpolation implementation.

## Audit kinds

`ops.retry_dispatch`, `ops.requeue_dead`, `ops.force_transition`,
`ops.edit_context`, `ops.suspend`, `ops.resume` are written by
`ops_actions.py` and covered by `tests/test_ops_actions.py`.
`subworkflow.*` is covered by `tests/test_subworkflow_links.py`; `task.*`
by the task-inbox suites.
