# Workflow DSL reference

This is the reference for the JSON workflow definition format. The
authoritative sources are the pydantic models in
`python/flowforge-core/src/flowforge/dsl/workflow_def.py` and the JSON schema
in `python/flowforge-core/src/flowforge/dsl/schema/workflow_def.schema.json`.
`flowforge validate` checks a document against the schema first, then the
compiler checks topology and engine support.

Every object is closed (`additionalProperties: false`). A misspelled key fails
validation.

Status values used below:

- **Executes**: the validator accepts it and the engine runs it.
- **Rejected**: the model and schema accept it, but `flowforge validate`
  fails with "declared but not implemented by the engine". Do not ship a
  definition that uses it.

## Top level

| Field | Required | Notes |
|---|---|---|
| `key` | yes | Lowercase identifier, `^[a-z][a-z0-9_]*$`. |
| `version` | yes | Free string. |
| `subject_kind` | yes | Kind of entity the instance is about, such as `claim`. |
| `initial_state` | yes | Must name a declared state. |
| `metadata` | no | Free-form object. |
| `execution` | no | Execution policy for outbox-dispatched effects. See [Execution policy](#execution-policy). |
| `states` | yes | List of states. |
| `transitions` | no | List of transitions. |
| `escalations` | no | List of SLA-driven escalations. |

## States

| Field | Notes |
|---|---|
| `name` | Unique within the workflow. |
| `kind` | One of the state kinds below. |
| `swimlane` | Display lane in the designer and diagrams. |
| `form_spec_id` | Form shown to the actor in a manual state. |
| `documents` | List of document requirements (objects). |
| `sla` | See [SLA](#sla). |
| `subworkflow_key` | Child workflow key. Used only by `subworkflow` states. |
| `fork_items_expr` | Dot-path into the instance context that holds the list to fan out over. Used by `parallel_map` states. |
| `hibernate_seconds` | Seconds before auto-wake. `0` means wake by manual action only. Used by `hibernate` states. |

### State kinds

| Kind | Status | Meaning |
|---|---|---|
| `manual_review` | Executes | Waits for an actor to fire an event. |
| `automatic` | Executes | Moves on an event without waiting for a human. |
| `parallel_fork` | Executes | Opens parallel regions (tokens). Paired with `parallel_join`. |
| `parallel_join` | Executes | Joins parallel regions. |
| `terminal_success` | Executes | Final state, successful. |
| `terminal_fail` | Executes | Final state, failed. |
| `parallel_map` | Rejected | Dynamic fan-out over a list in context. The helper in `engine/dynamic_fork.py` exists, but the validator blocks the state kind. |
| `hibernate` | Rejected | Long-running suspension. The helper in `engine/hibernate.py` exists, but the validator blocks the state kind. |
| `timer` | Rejected | Time-based wait. Helpers exist in `engine/timers.py`. |
| `signal_wait` | Rejected | Waits for an external signal. Helpers exist in `engine/signals.py`. |
| `subworkflow` | Rejected | Runs a child workflow. Helpers exist in `engine/subworkflow.py`. A workflow cannot name itself as its child. |

Use the `start_subworkflow` effect for child workflows. The `subworkflow`
state kind is not yet accepted.

### SLA

```json
"sla": { "warn_pct": 80, "breach_seconds": 86400, "pause_aware": true }
```

- `warn_pct`: integer 1 to 99. Percentage of the budget at which to warn.
- `breach_seconds`: integer, at least 60.
- `pause_aware`: default `true`. Paused time does not count toward the budget.

The breach detector lives in `engine/sla_scheduler.py`.

## Transitions

| Field | Notes |
|---|---|
| `id` | Unique transition id. |
| `event` | Event name that triggers the transition. |
| `from_state`, `to_state` | Must name declared states. |
| `priority` | Integer, default `0`. Two transitions with the same `from_state`, `event`, and `priority` are a compile error. |
| `guards` | List of guards. All must pass. |
| `gates` | List of gates. All must pass. A failed gate blocks the transition and is reported in `gate_denials`. |
| `effects` | Ordered list of effects, run in phase 2 of the fire. |

### Guards

A guard is `{ "kind": "expr", "expr": <expression> }`. It is the only guard
kind. Expressions use the frozen operator registry (`{"var": "..."}`,
comparisons, boolean and arithmetic operators). Unknown operators raise. The
same operator set is implemented in TypeScript and checked for parity by
`tests/cross_runtime/fixtures/expr_parity_v2.json`.

### Gates

| Kind | Status | Fields used |
|---|---|---|
| `permission` | Executes | `permission`: the RBAC permission the actor must hold. |
| `expr` | Executes | `expr`: expression that must evaluate true. |
| `documents_complete` | Executes | `subject_kind`, `subject_id` (defaults to the instance). |
| `approval` | Executes | `tier`, `ref`: approval tier or reference. |
| `checklist_complete` | Executes | `ref`: checklist key, read from `__checklists__` in context. |
| `co_signature` | Rejected | |
| `compliance` | Rejected | |
| `custom_webhook` | Rejected | |

Gate fields `policy` and `task_kind` are accepted by the model but the gate
evaluator does not read them.

A gate that the engine cannot enforce is rejected at compile time rather than
passing silently.

### Effects

| Kind | Status | Notes |
|---|---|---|
| `create_entity` | Executes | Calls the host `EntityAdapter`. Uses `entity`, `values`. |
| `update_entity` | Executes | Emits an update request for `entity`. `target` is an expression that yields the entity id. `values` is the payload. |
| `set` | Executes | Writes `expr` (evaluated in strict mode) to the context path `target`. |
| `notify` | Executes | Emits a `wf.notify` outbox envelope. Uses `template`. |
| `audit` | Executes | Writes an audit record. `template` overrides the event kind. |
| `emit_signal` | Executes | Emits a `wf.signal` outbox envelope for `signal`. |
| `start_subworkflow` | Executes | Starts the child workflow named by `subworkflow_key`. |
| `compensate` | Executes | Appends `compensation_kind` and `values` to the saga ledger. |
| `http_call` | Executes | Emits a `wf.http_call` outbox envelope for `url`. |
| `fork_items` | Executes | Evaluates `expr` to a list and emits one outbox row per item, each with `index` and `total`. A non-list result raises. |
| `hibernate` | Rejected | |

Effect field `retry` (`RetryPolicy`) is accepted by the model and schema, but
no engine or worker code reads it. Use the top-level `execution` policy for
retry behaviour instead.

#### `fork_items` example

```json
{
  "kind": "fork_items",
  "expr": { "var": "context.line_items" }
}
```

Each item becomes an independent outbox row, so a failing item retries without
re-running the others. Aggregation is the host's job. The helper
`record_map_item_result` in `engine/map_items.py` gives a deterministic,
order-preserving aggregate, but the engine does not call it.

## Execution policy

The top-level `execution` block sets retry and timeout behaviour for effects
that emit outbox rows (`notify`, `fork_items`, `emit_signal`).

```json
"execution": { "max_attempts": 5, "backoff_seconds": 10, "timeout_seconds": 30, "delay_seconds": 0 }
```

| Field | Range | Default | Behaviour |
|---|---|---|---|
| `max_attempts` | 1 to 100 | 3 | Total attempts, including the first. |
| `backoff_seconds` | 0 to 86400 | 5 | Base backoff. The wait before each retry is `min(backoff_seconds * (retries_so_far + 1), 3600)` seconds. |
| `timeout_seconds` | 1 to 86400, or null | null | Dispatch time limit per attempt. |
| `delay_seconds` | 0 to 86400 | 0 | Used as the wait before the first retry when `backoff_seconds` is 0. |

The policy is copied into each outbox body as `execution`. The outbox worker
(`flowforge-outbox-pg`) enforces it. If a definition has no `execution` block,
the worker's own defaults apply, which are not the defaults shown above.

## Escalations

```json
{
  "trigger": { "kind": "sla_breach", "state": "review" },
  "actions": [ { "kind": "notify", "role": "supervisor", "template": "sla_breach" } ],
  "cooldown_seconds": 600
}
```

- `trigger.kind`: `sla_breach` (optionally scoped to `state`) or `manual`.
- `actions`: each has a `kind`, and optionally `role` and `template`.
- `cooldown_seconds`: minimum gap between repeated escalations. Default 600.

Escalations are run by `engine/sla_scheduler.py`.

## Runtime behaviour

When a fire is blocked, the engine returns a `FireBlocked` value with:

- `reason`: `gate_blocked`, `guard_blocked`, or `no_matching_transition`.
- `event`, `state`: the event attempted and the current state.
- `available_events`: events that would be accepted from this state.
- `gate_denials`: the gate kind and detail for each denied gate.

The FastAPI runtime returns this as `blocked` in its fire response
(`flowforge_fastapi/router_runtime.py`).

The designer's simulator (`js/flowforge-designer/src/simulation.ts`) reports
its own reason set (`no_transition`, `max_steps`) and does not yet match the
engine's names.

## Validation commands

```bash
uv run flowforge validate --def path/to/definition.json
uv run flowforge simulate --def path/to/definition.json --events submit
uv run flowforge verify    # checks deployed definitions against the engine
```

`flowforge validate` runs schema validation first, then the compiler checks:
state kinds, topology (unreachable and dead-end states), duplicate priorities,
effect and gate support, expression arity, subworkflow cycles, and lookup
permissions.

## TypeScript types

`js/flowforge-types/src/workflow_def.ts` is generated from the JSON schema.
After changing the schema, run `pnpm run gen` from `js/flowforge-types`. Run
`pnpm run gen:check` to confirm the generated file is current. No CI job runs
that check yet.

## Keeping this document accurate

`python/flowforge-core/tests/unit/test_dsl_schema_sync.py` fails if the JSON
schema's state kinds, gate kinds, effect kinds, or object fields diverge from
the pydantic models. Status tables in this document are not checked by a test.
When you add or remove a kind, update the status table in the same change.
