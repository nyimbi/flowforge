# M5: Operations console and operator actions

Status: not started. Depends on: M1 (timers, stuck logic), M2 (task views). Blocks: nothing in this plan.

Decision IDs (O-xx) are in `decisions.md`.

## Goal

Three audiences can see the state of the workflow estate and act on it safely: executives see counts and trends, managers see tasks and bottlenecks, and operators see stuck and failed work and can fix it. Every action is idempotent, audited, and, where it changes an instance, a normal engine fire.

## Existing code (verified)

| Symbol | File | Use |
|---|---|---|
| `/api/overview` and the dashboard app | `python/flowforge-fastapi/src/flowforge_fastapi/dashboard.py` | extended, shape kept (O-05) |
| `wf.state_changed` envelope, `seq`, the state stream | `python/flowforge-fastapi/src/flowforge_fastapi/realtime.py` | live updates (O-06) |
| `WorkflowEventsHub` | `python/flowforge-fastapi/src/flowforge_fastapi/ws.py` line 51 | transport |
| `workflow_events` (columns `id`, `tenant_id`, `instance_id`, `seq`, `event`, `from_state`, `to_state`, `transition_id`, `actor_user_id`, `payload`, `occurred_at`) | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/models.py` line 175 | rollup source |
| `workflow_instances` | same file, line 113 | instance counts, `terminal` flag, `updated_at` |
| `outbox` (`tenant_id`, `instance_id`, `idx`, `kind`, `args`, `status`, `created_at`, `updated_at`) | same file, line 228 | retry actions |
| `OutboxStatus`: `pending`, `in_flight`, `dispatched`, `dead` | `python/flowforge-outbox-pg/src/flowforge_outbox_pg/worker.py` line 131 | retry rules (O-07) |
| `workflow_instance_quarantine` | same file, line 269 | suspend and resume (O-07) |
| `business_calendars`, `pending_signals` | same file, lines 303 and 336 | not used directly |
| `replay` package | `python/flowforge-core/src/flowforge/replay/` | `replay-snapshot` (O-07) |
| `ports/settings.py` `SettingsPort`, `ports/metrics.py` `MetricsPort` | ports | feature flag and metrics |
| `js/flowforge-runtime-client` | `js/flowforge-runtime-client/` | client for the ops API |
| `OverviewSummary`, `RuntimeOverview` | `js/flowforge-designer/src/` | designer embed (O-11) |

New files:
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/alembic_bundle/versions/r6_metrics_rollup.py`
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/rollup.py`: the rollup job and queries
- `python/flowforge-fastapi/src/flowforge_fastapi/ops_router.py`
- `python/flowforge-fastapi/src/flowforge_fastapi/ops_actions.py`: one function per action
- `js/flowforge-ops-console/` (package `@flowforge/ops-console`, O-01)

Revision number: check with `ls` for the next free number (M1 uses `r3`, M2 `r4`, M3 `r5`).

## Work units

### U5-1. Rollup table and job

Table `workflow_metrics_rollup` (decision O-02):

| column | type |
|---|---|
| `tenant_id` | String(64), part of PK |
| `bucket_start` | timestamptz (hour, UTC), part of PK |
| `def_key` | String(255), part of PK |
| `state` | String(128), part of PK |
| `entered_count` | Integer not null default 0 |
| `exited_count` | Integer not null default 0 |
| `dwell_seconds_sum` | Numeric(20,3) not null default 0 |
| `dwell_seconds_count` | Integer not null default 0 |
| `breach_count` | Integer not null default 0 |
| `failure_count` | Integer not null default 0 |

Primary key `(tenant_id, bucket_start, def_key, state)`.

Rollup SQL (`rollup.py`). Dwell time comes from consecutive events of one instance, using a window function. The dwell of a state is the gap between the event that entered it and the next event of the same instance:

```sql
WITH ordered AS (
  SELECT tenant_id, instance_id, to_state AS state, occurred_at,
         LEAD(occurred_at) OVER (PARTITION BY instance_id ORDER BY seq) AS left_at,
         LEAD(to_state)   OVER (PARTITION BY instance_id ORDER BY seq) AS next_state
  FROM workflow_events
  WHERE tenant_id = :tenant AND occurred_at >= :start AND occurred_at < :end
)
SELECT tenant_id, date_trunc('hour', occurred_at) AS bucket_start, state,
       COUNT(*) AS entered_count,
       COUNT(left_at) AS exited_count,
       COALESCE(SUM(EXTRACT(EPOCH FROM (left_at - occurred_at))), 0) AS dwell_seconds_sum,
       COUNT(left_at) AS dwell_seconds_count
FROM ordered
GROUP BY 1, 2, 3
```

`def_key` is joined from `workflow_instances`. `breach_count` and `failure_count` come from `workflow_events` where `event IN ('sla_breach')` and where `to_state` is a `terminal_fail` state (use the `event` column for breach; for failure, join the state kind from the definition store and count `to_state` values of kind `terminal_fail`).

Upsert: `INSERT ... ON CONFLICT (tenant_id, bucket_start, def_key, state) DO UPDATE SET ...` with the new values (replace, not add). That makes the job idempotent (O-03).

Job: every 5 minutes, recompute the last two buckets. A bucket more than two hours old is final and is not recomputed.

Tests `python/flowforge-sqlalchemy/tests/test_rollup.py` (scratch Postgres, seeded events, not mocks):
1. `rollup_matches_hand_count`: seed three instances through `a` to `b` in one hour, with known dwell. The rollup row for `a` has `entered_count = 3` and `dwell_seconds_sum` equal to the seeded total.
2. `rollup_idempotent`: run twice. Same rows, no double counting.
3. `final_bucket_not_recomputed`: change an event in a bucket older than 2 hours. The rollup value does not change.

Commit: `feat(sqlalchemy): hourly metrics rollup with idempotent upsert`

### U5-2. Overview endpoint

`GET /api/overview` keeps its current response shape (O-05). Its counts come from `workflow_instances` using the index on `(tenant_id, terminal, state)` (add this index in `r6` if it is not present; check with `rg -n "terminal" models.py`). Throughput and breach counts for the last 24 hours come from the rollup.

Performance acceptance (O-05): seed 1,000,000 instances with a SQL `generate_series`. The overview returns in under 200 ms p95 over 50 requests on the CI database. Record the numbers in the PR. If the target is missed, add the index and re-measure. Do not change the target.

Test `python/flowforge-fastapi/tests/test_ops_overview.py`: response keys unchanged from the current shape (compare with the existing test fixture); counts match a hand count.

Commit: `feat(fastapi): overview counts from the index and the rollup`

### U5-3. Stuck detection

`GET /ops/stuck?limit=100` (O-04). An instance is stuck when `terminal` is false and `now - updated_at` exceeds `max(86400, 2 * p90_dwell)` for its `(def_key, state)`. `p90_dwell` is the 90th percentile over the last 7 days of rollups, computed per bucket as `dwell_seconds_sum / dwell_seconds_count`. Use `percentile_cont(0.9)`.

Response: `{items: [{instance_id, def_key, state, idle_seconds, threshold_seconds}], next_cursor}`. Ordered by `idle_seconds` descending. `limit` 1 to 100.

Test `test_stuck.py`: an instance idle for 2 days in a state whose p90 is 1 hour is returned. An instance idle for 2 hours with a p90 of 1 hour is not (the threshold is 86400 s, the floor).

Commit: `feat(fastapi): stuck-instance detection`

### U5-4. Live updates with resync

The client subscribes to the state stream (`realtime.py`, `wf.state_changed`, each message carries `seq`). It stores the last `seq` per instance.

On reconnect, call `GET /instances/{id}/events?since_seq=<n>` (add this endpoint if it does not exist: check `rg -n "since_seq" python/flowforge-fastapi/src`). Drop any message whose `seq` is at or below the stored value.

Backoff (O-06): 1, 2, 4, 8, 16, then 30 seconds forever.

Test `js/flowforge-ops-console/__tests__/resync.test.ts` (vitest, with a fake socket): drop the socket after seq 5, reconnect, the client fetches since 5, receives 6 to 8, and the final state has no duplicate and no gap. Canary: remove the `seq <= stored` filter; the test fails with a duplicate.

Commit: `feat(ops-console): live updates with seq-based resync`

### U5-5. Operator actions (server)

File `ops_actions.py`. One async function per action, each taking `(ctx: OpsContext, ...)`. Each writes exactly one audit event `ops.<action>` through the `AuditSink` port, with `reason` where the action requires it.

Every route in `ops_router.py`:
- requires `workflow.ops.act` (`RbacResolver.has_permission`) and the `ops.enabled` setting (O-12, default false, returns 404 when off);
- requires an `Idempotency-Key` header (same check as `router_runtime.py` line 259);
- returns 409 on a conflict and 422 on a validation error (G-08).

Actions (exact rules from O-07):

| route | rule | writes |
|---|---|---|
| `POST /ops/outbox/{id}/retry-dispatch` | only `in_flight` rows with `updated_at` older than 300 s; sets `pending` and `updated_at = now` | outbox |
| `POST /ops/outbox/{id}/requeue-dead` | only `dead`; sets `pending` and `updated_at = now` | outbox |
| `GET /instances/{id}/replay` | read only: returns the snapshot and the current state as a diff using `flowforge.replay` | none |
| `POST /instances/{id}/force-transition` | body `{to_state, reason}`; `len(reason) >= 10`; instance not terminal; `to_state` exists in the definition; sets `state`, emits `wf.state_changed`; runs no effects | instance, envelope |
| `POST /instances/{id}/suspend` | inserts `workflow_instance_quarantine` with `reason = "ops_suspend"` | quarantine |
| `POST /instances/{id}/resume` | sets `cleared_at` on the open quarantine row | quarantine |
| `POST /instances/{id}/cancel` | fires event `cancel` through `fire_request`; 409 if no transition matches | instance |
| `POST /instances/{id}/edit-context` | body is an RFC 6902 JSON Patch on `context`; `dry_run=true` returns the diff only; audit stores SHA-256 before and after | instance |
| `POST /ops/outbox/{id}/release-quarantine` | sets `cleared_at` | quarantine |

`force-transition` never runs effects and never calls `fire()`. It is a direct state write in one transaction with the audit event and the `wf.state_changed` envelope. This is deliberate: effects are not replayed by an operator. The reason is stored and shown in the instance history as `ops:force:<from>-><to>`.

`edit-context`: apply the patch with the `jsonpatch` package (add it as a dependency of `flowforge-fastapi` and record the research note in `docs/research/sota-parity-ops/README.md`). Reject a patch that touches `context.__*__` keys (reserved, for example `__subworkflow_depth__`) with 422.

Tests `python/flowforge-fastapi/tests/test_ops_actions.py` (real Postgres):
1. `retry_only_in_flight_stale`: a fresh `in_flight` row returns 409; a stale one becomes `pending`.
2. `force_transition_needs_reason`: reason of 9 characters returns 422.
3. `force_transition_writes_audit_and_envelope`: one audit row `ops.force_transition`, one `wf.state_changed`.
4. `edit_context_dry_run_changes_nothing`.
5. `edit_context_rejects_reserved_keys`: patch on `context.__subworkflow_depth__` returns 422.
6. `action_idempotent`: same `Idempotency-Key` twice gives one audit row.
7. `ops_disabled_returns_404`.

Commit per group: `feat(fastapi): ops routes with permission, idempotency, and audit`, then `feat(fastapi): force-transition and context edit with audit`.

### U5-6. Bulk actions

`POST /ops/bulk/{action}` (O-08). Body `{instance_ids: [...] (max 500), dry_run: bool, reason?: str}`.

Dry run returns `{plan: [{instance_id, would: "..."}], plan_token}`. `plan_token` is `sha256(json.dumps(sorted(ids)) + action)` as hex.

Apply requires `plan_token` in the body. A mismatch returns 409. Each instance runs as its own action with its own audit event. One failure does not roll back the others. Response: `{results: [{instance_id, status: "ok"|"error", detail}]}`.

Test: `bulk_partial_failure`: three instances, one terminal. Two succeed, one error. Response lists all three.

Commit: `feat(fastapi): bulk operator actions with dry-run plan token`

### U5-7. Roles

Roles (O-09) are permission bundles registered at startup with `RbacResolver.register_permission`:
- `executive`: `workflow.overview.read`.
- `manager`: `workflow.overview.read`, `workflow.task.read`, `workflow.task.reassign`.
- `operator`: `workflow.overview.read`, `workflow.ops.act`, `workflow.task.read`.

The UI hides controls a role lacks. The API enforces the same rules. Test `test_roles.py`: an executive calling `force-transition` gets 403.

Commit: `feat(fastapi): ops role bundles`

### U5-8. Console package

Package `js/flowforge-ops-console` (`@flowforge/ops-console`, O-01). Added to `js/pnpm-workspace.yaml`. Depends on `react` and `@flowforge/runtime-client`. It must not depend on `reactflow`. Check with a test (`__tests__/deps.test.ts` reads `package.json` and asserts the absence).

Views (O-10):
- Overview (executive): counts, 24 h throughput, breach rate.
- Tasks (manager): list from `GET /tasks` (M2), filters by status and scope.
- Instances and Stuck (operator): `GET /ops/stuck`, instance list.
- Instance detail: tabs Summary, Process, Instance. Process shows states with dwell and breach rate. Instance shows events and current state with timers.

Each operator action button opens a confirm step. Force-transition requires typing the target state name, which is a second check against a misclick. The reason field is a text area with the 10-character minimum shown in the label.

Accessibility: every table has a caption and column headers. Status is never colour alone (text label and icon with `aria-hidden`).

Tests: component tests for each view with fixture data; `axe` run through `@axe-core/react` in vitest, zero serious or critical violations.

Commit: `feat(ops-console): role-aware views and action confirmations`

### U5-9. Designer embed

The designer's Overview tab (`RuntimeOverview`) renders the `OverviewSummary` from `@flowforge/ops-console` when the host passes a `runtime` prop (O-11). `RuntimeOverview` stays as the fallback when the prop is absent.

Test in `js/flowforge-designer/__tests__/overview-embed.test.tsx`: with `runtime`, the summary renders; without it, the old view renders.

Commit: `feat(designer): embed ops overview when runtime is provided`

## Flag

`ops.enabled` (O-12, default false). Gates every `/ops/*` route and the console's action buttons. Read-only views need `workflow.overview.read` only and are gated by the same flag.

## Acceptance criteria

- Every named test passes. Canaries (the resync filter, and the retry staleness check) are shown to fail once.
- Performance: overview p95 under 200 ms at 1,000,000 instances, recorded with the seed script committed under `scripts/bench/ops_overview.sql`.
- Ratchets, conformance, and signoff pass. The new audit kinds (`ops.*`, `task.*`, `subworkflow.*`) are listed in `docs/audit-2026/signoff-checklist.md` with a test each.
- Accessibility: axe zero serious or critical violations on each view.
- Documents: `docs/ops-console.md` written with the role table and action table. docs-qa clean.

## Commit order

1. `feat(sqlalchemy): hourly metrics rollup with idempotent upsert` (U5-1)
2. `feat(fastapi): overview counts from the index and the rollup` (U5-2)
3. `feat(fastapi): stuck-instance detection` (U5-3)
4. `feat(ops-console): live updates with seq-based resync` (U5-4)
5. `feat(fastapi): ops routes with permission, idempotency, and audit` (U5-5a)
6. `feat(fastapi): force-transition and context edit with audit` (U5-5b)
7. `feat(fastapi): bulk operator actions with dry-run plan token` (U5-6)
8. `feat(fastapi): ops role bundles` (U5-7)
9. `feat(ops-console): role-aware views and action confirmations` (U5-8)
10. `feat(designer): embed ops overview when runtime is provided` (U5-9)
11. `docs(ops): console reference, roles, and action table`

Push after each commit. No AI attribution lines.

## Not in scope

- Alerting and paging. The stuck list is a view, not a notifier.
- Editing a definition from the console. Definitions change through the designer and publish flow only.
