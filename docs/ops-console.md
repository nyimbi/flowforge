# Ops console

The console brings instance counts, the human task inbox, the instance
browser, and stuck work into one operator surface.

![FlowForge operations console](screenshots/ops-console.png)


The ops console is a role-aware surface over the runtime and ops APIs. All
`/ops/*` routes are gated by the `ops.enabled` setting (default false: 404)
and by the permission for the action. Read-only views require
`workflow.overview.read` and are gated by the same flag.

## Roles

Role bundles are registered at startup through
`RbacResolver.register_permission` (`flowforge_fastapi.roles`). `executive`,
`manager`, and `operator` map to:

| Role | Permissions |
| --- | --- |
| `executive` | `workflow.overview.read` |
| `manager` | `workflow.overview.read`, `workflow.task.read`, `workflow.task.reassign` |
| `operator` | `workflow.overview.read`, `workflow.ops.act`, `workflow.task.read` |

The API enforces the same rules the UI displays. An executive calling
`POST /instances/{id}/force-transition` receives 403.

## Views

| View | Audience | Data |
| --- | --- | --- |
| Overview | executive, manager, operator | `GET /api/overview`: counts, 24 h throughput, breach rate |
| Tasks | manager | `GET /tasks`, filtered by status and scope |
| Instances and Stuck | operator | `GET /ops/instances`, `GET /ops/stuck` |
| Instance detail | operator | Summary, Process (dwell and breach rate), Instance (events, state, timers) |

Every action button has a confirm step. `force-transition` additionally
requires typing the target state name and a reason of at least 10 characters.
The reason field shows the minimum in its label. Tables carry captions and
column headers, and status is never colour alone.

## Actions

| Route | Rule | Writes |
| --- | --- | --- |
| `POST /ops/outbox/{id}/retry-dispatch` | `in_flight` older than 300 s | outbox row |
| `POST /ops/outbox/{id}/requeue-dead` | `dead` only | outbox row |
| `POST /instances/{id}/force-transition` | Non-terminal, valid target state, reason at least 10 chars | instance state, history, audit, `wf.state_changed` |
| `POST /instances/{id}/edit-context` | RFC 6902 patch; no `context.__*` keys; `dry_run` changes nothing | instance context, audit with before/after SHA-256 |
| `POST /instances/{id}/suspend` | Inserts quarantine row with reason `ops_suspend` | quarantine, audit |
| `POST /instances/{id}/resume` | Clears the open quarantine row | quarantine, audit |
| `POST /instances/{id}/cancel` | Fires `cancel` through `fire_request`; 409 when no transition matches | instance |
| `POST /instances/{id}/escalations/{id}` | Manual escalation, continues `run_no` | escalation run ledger, envelopes |
| `POST /ops/bulk/{action}` | Dry run returns a plan and `plan_token`; apply requires the matching token | one action and audit event per instance |

Force-transition writes state directly and never calls `fire()` or replays
effects. The operator's reason is stored in the instance history as
`ops:force:<from>-><to>`.

## Bulk plans

`POST /ops/bulk/{action}` accepts up to 500 instance ids. A dry run returns
`{plan: [{instance_id, would}], plan_token}` where the token is
`sha256(json.dumps(sorted(ids)) + action)`. Applying with a mismatched token
returns 409. Results are reported per instance as `ok` or `error`; one failure
does not roll back the others.

## Errors

| HTTP | Cause |
| --- | --- |
| 403 | Missing `workflow.ops.act` |
| 404 | `ops.enabled` false, unknown instance, or unknown definition |
| 409 | Conflict: stale claim, plan-token mismatch, terminal instance |
| 422 | Validation: short reason, invalid patch, reserved context key, bad plan size |

Every successful action writes one audit event named `ops.<action>` with the
actor and tenant. Operator audit kinds are listed in the signoff checklist.

## Live updates

`GET /instances/{id}/events?since_seq=<n>` streams instance snapshots with a
monotonic `seq`. The client stores the last seq and drops messages at or
below it. On reconnect it replays from `since_seq` with backoff of 1, 2, 4, 8,
16, then 30 seconds. `js/flowforge-ops-console/src/realtime.ts` implements the
client; `__tests__/resync.test.ts` covers the duplicate filter with a fake
socket and a canary that shows the duplicate when the filter is removed.
