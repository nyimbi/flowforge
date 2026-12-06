# Sub-workflows

A parent workflow can spawn a child, wait for it, and decide what happens
when it leaves the state before the child finishes. Links are durable rows
in `workflow_instance_links` (Alembic revision `r5_subworkflow_links`).

## Spawn

Entering a `subworkflow` state emits `wf.subworkflow.start`. The handler
pins the child definition version at spawn time, applies the input mapping,
records the link, and writes audit `subworkflow.started`. Re-running the
handler for the same `(parent, state)` is a no-op (idempotent).

## Mapping

`subworkflow_input` maps child context paths to parent context dot-paths
(`^context(\.[A-Za-z_][A-Za-z0-9_]*)+$`). `subworkflow_output` maps parent
context targets to child source paths. Both are validated at load time and
only allowed on `subworkflow` states.

## Close policies

- `terminate`: mark the child `terminal_fail` with reason `parent_closed`.
- `request_cancel`: fire `parent_cancelled` on the child; the child decides.
- `abandon`: drop the link; the child keeps running and its terminal state
  fires nothing on the parent.

## Failure and late completion

A child reaching `terminal_fail` fires `subworkflow_failed` on the parent.
A child reaching a terminal state after its link has closed writes audit
`subworkflow.late_completion` and fires nothing.

## Depth

Each spawned child carries `__subworkflow_depth__`. A depth of 10 or more
refuses the spawn with `subworkflow_failed` reason `depth_exceeded`.

## Timeout

A state with `subworkflow_timeout_seconds` arms a `subworkflow_timeout`
timer. When it fires, the close policy applies and the parent fires
`subworkflow_timeout`.

## Tree endpoint

`GET /instances/{id}/children?depth=1..5` returns the child tree from a
recursive CTE bounded by depth. Tenant scoping is part of the query.
