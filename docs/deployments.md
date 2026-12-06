# Definition deployments (P1)

FlowForge pins every workflow instance to `(def_key, def_version)`. A
*deployment* is a host-side rollout record that decides which of two
published versions new instances pin to. Already-running instances keep
their pinned version; rollback never rewrites history.

## Pipeline

`prepare → validate → build → shadow → canary → promote → done`

Each stage has named evidence gates (`schema_valid`, `semver_valid`,
`checksum_recorded`, `shadow_smoke_passed`, `error_budget_ok`,
`signoff_recorded`). `POST /deployments/{id}/stage` refuses to advance
until every gate for the current stage passes, returning `422` with the
missing gate names. `run_stage` accepts an optional predicate so a host can
compare a numeric SLO instead of truthiness.

## Strategies

- `immediate`: all new instances go to green.
- `blue_green`: atomic switch when `canary_percentage` reaches 100.
- `canary`: deterministic `sha256(subject) % 100` bucket; steps are
  5 → 25 → 50 → 100 %. Repeating the same subject always lands in the same
  bucket, so a user never flip-flops between versions mid-process.

Pause/resume/rollback are guarded transitions (`ensure_transition`).
Rollback zeroes traffic to green; completed and rolled-back deployments
are terminal.

## HTTP surface

`build_deployments_router(store=...)` mounts `/deployments`:

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/deployments` | prepare a rollout |
| GET | `/deployments` | list (optional `?def_key=`) |
| GET | `/deployments/{id}` | read one |
| GET | `/deployments/resolve?def_key=&subject=&fallback=` | version for a new instance |
| POST | `/deployments/{id}/start` | prepared → running |
| POST | `/deployments/{id}/stage` | run current stage's gates |
| POST | `/deployments/{id}/pause` | running → paused |
| POST | `/deployments/{id}/resume` | paused → running |
| POST | `/deployments/{id}/rollback` | stop routing to green |

Tenant comes from the trusted `TenantResolver`, never the request body;
all store queries are tenant-scoped. Storage is the `workflow_deployments`
table added by Alembic revision `r11_deployments`. The active-instance partial index for fast counts is `r12_instances_active_index`.

## Tests

- `python/flowforge-sqlalchemy/tests/test_deployments.py`: strategy math,
  gate evaluation, transitions, real-SQLite store CRUD/tenant isolation.
- `python/flowforge-sqlalchemy/tests/test_alembic_upgrade.py`: r11 and r12 migration chains.
- `python/flowforge-fastapi/tests/test_deployments_router.py`: end-to-end
  router flow against a real SQLite store.
