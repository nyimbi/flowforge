# Human tasks

Human tasks are durable work items emitted when a workflow enters a
`manual_review` state. The engine emits `wf.human_task.create`; the host
resolves candidates through `RbacResolver` and inserts the task and its
candidate snapshot in one transaction (`flowforge-sqlalchemy.task_inbox`).
The table layout and indexes are defined by Alembic revision `r4_human_tasks`.

## State machine

```
                 claim (version check)                 complete
   open  ─────────────────────────────▶ claimed ───────────────────▶ completed
     ▲                                    │
     └────────────── release ─────────────┘
                                          │
                                          ├── reassign ──▶ claimed (new assignee)
                                          └── delegate ──▶ delegate row (state unchanged)

   any non-terminal state ── cancel (parent left the state) ──▶ cancelled
```

- `open` → `claimed` is the only contended transition. It is guarded by an
  atomic `UPDATE ... WHERE status = 'open' AND version = :v`; exactly one of
  concurrent claims with the same expected version succeeds.
- `claimed` → `open` (`release`) is available to the current assignee only.
- `claimed` → `completed` (`complete`) is available to the assignee or an
  undelegated time-boxed delegate. The decision must be one of the task's
  `allowed_events`.
- `cancelled` is terminal and is written by `cancel(instance_id, state, seq)`
  when the parent leaves the state; it bumps `version`.
- Every successful mutation increments `version`. Stale writes are rejected
  with `TaskConflict`.

Candidate snapshots are capped at 500 principals, sorted by id. When the
snapshot is truncated, `candidates_truncated` is set and audit
`task.candidates_truncated` is written alongside `task.created`.

## Endpoints

All routes are mounted by `build_tasks_router()` under `/tasks` (plus the
common prefix passed to `mount_routers`). Identity comes from the
`PrincipalExtractor`; tenant scoping comes from the host, never from the body.

| Method | Path | Body | Response | Notes |
| --- | --- | --- | --- | --- |
| `GET` | `/tasks` | none | `{items, next_cursor}` | `scope=group`, `status=open`, `limit=50`; keyset cursor |
| `GET` | `/tasks/{task_id}` | none | `{id, status}` | Snapshot projection |
| `POST` | `/tasks/{task_id}/claim` | `{expected_version, principal_id?}` | `HumanTaskView` | Version-checked; assignee becomes the caller |
| `POST` | `/tasks/{task_id}/complete` | `{decision, values, principal_id?}` | `HumanTaskView` | Decision must be in `allowed_events` |
| `POST` | `/tasks/{task_id}/release` | none | `HumanTaskView` | Current assignee only |
| `POST` | `/tasks/{task_id}/reassign` | `{to_principal_id}` | `HumanTaskView` | Requires `workflow.task.reassign` |
| `POST` | `/tasks/{task_id}/delegate` | `{to_principal_id, until}` | `{id, delegate, until}` | Assignee only; `until` in the future, max 14 days |

The list endpoint's `HumanTaskView` exposes `id`, `tenant_id`, `instance_id`,
`state`, `title`, `status`, `assignee_id`, `priority`, `due_at`, `version`,
`allowed_events`, `form_spec_id`, and `candidates_truncated`.

## Errors

| HTTP | Exception | When |
| --- | --- | --- |
| 422 | `TaskInvalid` | Bad cursor/limit, invalid decision, `until` not in the future or beyond 14 days |
| 404 | `TaskNotFound` | Task id absent or outside the caller's tenant |
| 403 | `TaskNotAllowed` | Not a candidate, not the assignee/delegate, or missing RBAC permission |
| 409 | `TaskConflict` | Version mismatch, task no longer open, or lost claim race |
| 500 | other | Unexpected adapter failure |

## Permissions

| Permission | Used by |
| --- | --- |
| `workflow.task.read` | Viewing the list and task detail; the `executive`/`manager`/`operator` role bundles include it |
| `workflow.task.claim` | Candidate resolution at creation and the `claim` transition |
| `workflow.task.reassign` | `reassign` and the list scope `all` |

Scope passed to RBAC is the instance (`tenant_id`, `resource_id=instance_id`,
`resource_kind="instance"`). Candidate resolution uses the same permission
with a definition scope. Unknown roles are viewers.

## Events and audit

| Kind | Emitted when |
| --- | --- |
| `task.created` | Task row and candidate snapshot committed |
| `task.candidates_truncated` | More than 500 candidates were supplied |
| `task.delegated` | A time-boxed delegation was inserted |
| `task.claimed`, `task.completed` | Published on the task topic through `WorkflowEventsHub` |

The worker drains `wf.human_task.create` envelopes; task completion fires the
workflow event named by the decision in the same transaction as the task row.
