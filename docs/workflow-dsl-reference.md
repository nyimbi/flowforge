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
| `triggers` | no | List of schedule triggers (`cron`, `interval`, `once`). See [Triggers](#triggers). |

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
| `timer_seconds` | Required for `timer` states. Seconds to wait, at least 1. |
| `signal_name` | Required for `signal_wait` states. The event that releases the wait. |
| `subworkflow_input` | Child context path to parent path mapping. Only on `subworkflow` states. |
| `subworkflow_output` | Parent context key to child path mapping. Only on `subworkflow` states. |
| `subworkflow_close` | `terminate`, `abandon`, or `request_cancel` (default). |
| `subworkflow_timeout_seconds` | Arms a `subworkflow_timeout` timer when set. |
| `ai` | `AiCallSpec` config. Only on `ai_call` states and effects. |

### State kinds

| Kind | Status | Meaning |
|---|---|---|
| `manual_review` | Executes | Waits for an actor to fire an event. |
| `automatic` | Executes | Moves on an event without waiting for a human. |
| `parallel_fork` | Executes | Opens parallel regions (tokens). Paired with `parallel_join`. |
| `parallel_join` | Executes | Joins parallel regions. |
| `terminal_success` | Executes | Final state, successful. |
| `terminal_fail` | Executes | Final state, failed. |
| `parallel_map` | Executes | Fans out one token per item in a list. See [Wait and fan-out states](#wait-and-fan-out-states). |
| `timer` | Executes | Waits until a deadline, then accepts `timer_elapsed`. See [Wait and fan-out states](#wait-and-fan-out-states). |
| `signal_wait` | Executes | Waits for an external event named by `signal_name`. See [Wait and fan-out states](#wait-and-fan-out-states). |
| `subworkflow` | Executes | Waits for a child workflow named by `subworkflow_key`. See [Wait and fan-out states](#wait-and-fan-out-states). |
| `ai_call` | Executes | Calls a governed model and waits for `ai_result` or `ai_failed`. See [AI calls](#ai-calls). |
| `hibernate` | Executes | Long-running suspension. Entering the state writes `__hibernate__` and arms a wake timer; only the `wake` event releases it. |

The `start_subworkflow` effect is a separate, fire-and-forget request to start
a child. Use the `subworkflow` state kind when the parent must wait for the
child's result.

## Wait and fan-out states

These kinds park the instance until something outside the transition arrives.
The validator checks each kind's shape so an instance cannot wait on an event
that no transition accepts.

### `parallel_map`

```json
{ "name": "review_lines", "kind": "parallel_map", "fork_items_expr": "order.lines" }
```

- `fork_items_expr` is a dot-path into the instance context. It must resolve
  to a list, or the fire fails and the state does not change.
- The state must have exactly one outgoing transition, the **branch template**.
  Its target is where each item's token starts. The template cannot declare
  guards, gates, or effects. Its event is never fired, so name it for
  readability.
- The branch target must lead to a single `parallel_join` state.
- On entry, the engine creates one token per item. Each token's context holds
  `index`, `item`, and `total`. Guards on the branch target's transitions can
  read them as `{"var": "token.item"}`.
- Advance each token with `fire(..., token_id=...)`. A primary fire is blocked
  while any token is outstanding. When the last token reaches the join, the
  instance moves to the join and takes its outgoing transition.
- An empty list skips the branches and runs the join's outgoing transition
  at once.
- Retries are per token. A failed token leaves its siblings alone, and the host
  re-fires that token. Engine-side aggregation of item results is not provided.
- Requires parallel-fork support. Entering the state with
  `FLOWFORGE_FORKS_ENABLED=0` fails.

### `timer`

```json
{ "name": "cooling_off", "kind": "timer", "timer_seconds": 86400 }
```

- `timer_seconds` is required, at least 1.
- Entering the state records a deadline in `context.__timer__.fire_at` (ISO
  8601). The deadline is stored, so a reloaded or replayed instance keeps the
  original deadline.
- Every outgoing transition must use event `timer_elapsed`.
- Until the deadline passes, any fire is blocked with `timer_pending`.
- The host runs `TimerScheduler.check_timers(...)` on its own schedule. It fires
  `timer_elapsed` on each due instance and skips the rest.
- Deadlines use wall-clock time. Pause-aware timing (as used by `sla`) does not
  apply here.

### `signal_wait`

```json
{ "name": "await_approval", "kind": "signal_wait", "signal_name": "approved" }
```

- `signal_name` is required.
- Every outgoing transition must use event `signal_name`.
- While waiting, other events are blocked with `awaiting_signal`, and
  `available_events` lists the signal.
- The host routes an external signal to the instance by its id and fires
  `signal_name` with the signal's payload. The engine does not buffer a signal
  that arrives before the instance reaches the state. The host must retry it
  or store it.

### `subworkflow`

```json
{ "name": "run_check", "kind": "subworkflow", "subworkflow_key": "background_check" }
```

- `subworkflow_key` is required. A workflow cannot name itself.
- Every outgoing transition must use event `subworkflow_complete`.
- Entering the state records `context.__subworkflow__` with `status: running`
  and emits a `wf.subworkflow.start` outbox envelope. The envelope body carries
  `parent_instance_id`, `parent_def_key`, `subworkflow_key`, and `return_state`.
- The host starts the child, because it owns definition lookup and child
  storage. The engine does not start children itself.
- Other events are blocked with `awaiting_subworkflow`.
- The host fires `subworkflow_complete` on the parent when the child reaches a
  terminal state. The payload should include the child's instance id and
  output. The engine marks `__subworkflow__.status` as `complete` when the
  parent leaves the state. It does not check that the child id matches.
- Hosts must register a handler for `wf.subworkflow.start`. Otherwise the
  outbox dead-letters it.

### `ai_call`

```json
{
  "name": "summarise_claim",
  "kind": "ai_call",
  "ai": {
    "prompt_template": "Summarise {{claim}} for review",
    "inputs": { "claim": "context.claim_text" },
    "output_schema": { "type": "object", "properties": { "summary": { "type": "string" } } },
    "review": true
  }
}
```

Entering an `ai_call` state emits `wf.ai.call` with a `call_id`. While the
call is outstanding, only `ai_result` and `ai_failed` may advance the
instance; other events return `awaiting_ai_result`.

| `ai` field | Default | Rule |
|---|---|---|
| `model` | none | Must be in `ai.model_allow_list`. |
| `prompt_template` | required | Each `{{name}}` placeholder needs a matching input. |
| `inputs` | `{}` | Values are context dot-paths beginning with `context.`. |
| `output_schema` | `{}` | Valid JSON Schema, Draft 2020-12. |
| `max_tokens` | 1024 | 1 to 8192. |
| `max_cost_usd` | 0.50 | Greater than 0, at most 50. |
| `timeout_seconds` | 60 | 1 to 300. |
| `retries` | 2 | 0 to 3. |
| `review` | false | Output fields must be reviewable types. |

With `review: true` the worker emits `wf.human_task.create` instead of a
result, and the instance resumes on `approve` or `reject`. Refusal reasons,
settings, and replay behaviour are documented in
[AI execution](ai-execution.md).

### SLA

```json
"sla": { "warn_pct": 80, "breach_seconds": 86400, "pause_aware": true }
```

- `warn_pct`: optional integer percentage of the budget at which to warn.
- `breach_seconds`: optional integer breach budget.
- `pause_aware`: default `true`. Paused time does not count toward the budget.
- `clock`: `calendar` (default) or `business`. A business clock needs a
  `calendar_key` naming a tenant business calendar.
- `calendar_key`: required when `clock` is `business`.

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
| `co_signature` | Executes | `signers`: verified signatures in `context.__signatures__`. |
| `compliance` | Executes | `regime`, optional `evidence_key`; reads verified evidence in `context.__compliance__`. |
| `custom_webhook` | Executes | `url` (`https://` or `webhook://`), `method`, `timeout_seconds`, `projection_paths`; calls host `WebhookPort`. |

Gate field `policy` drives the `approval` policies `1_of_1`, `2_of_2`,
`n_of_m` (with `n` and `m`), and `authority_tier`. Gate field `task_kind`
filters documents for `documents_complete`. On other gate kinds both fields
are rejected at validation.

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
| `ai_call` | Executes | Emits `wf.ai.call` using the `ai` config. See [AI calls](#ai-calls). |
| `hibernate` | Executes | Writes `__hibernate__` context and emits `wf.timer.armed` when `hibernate_seconds > 0`. |

Effect field `retry` (`RetryPolicy`) is copied to outbox envelopes as
`effect_retry`. The outbox worker uses it as the first policy level, then the
top-level `execution` block, then worker defaults. Fields are not merged
across levels.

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
  "level": 1,
  "after_seconds": 0,
  "actions": [ { "kind": "notify", "role": "supervisor", "template": "sla_breach" } ],
  "cooldown_seconds": 600
}
```

- `trigger.kind`: `sla_warn`, `sla_breach`, or `manual`. A state scope is
  optional. A workflow may declare only one escalation level per state.
- `level`: escalation tier, at least 1. Default 1.
- `after_seconds`: delay before the escalation runs. Default 0.
- `repeat`: whether the escalation may fire again after cooldown. Default false.
- `actions`: each has a `kind` of `notify`, `reassign`, `fire_event`, or
  `create_ops_task`, with optional `role`, `template`, `level`,
  `after_seconds`, and `repeat`.
- `cooldown_seconds`: minimum gap between repeated escalations. Default 600.

Escalations are run by `engine/sla_scheduler.py`.

## Triggers

Top-level `triggers` describe schedules declaratively. A host arms them as
`workflow_schedules` rows; the sweep then claims due rows with
`FOR UPDATE SKIP LOCKED`. A definition alone does not start a worker.

| Field | Rule |
|---|---|
| `id` | Lowercase identifier, unique within the workflow. |
| `kind` | `cron`, `interval`, or `once`. |
| `expr` | Five-field cron expression. Required only for `cron`. |
| `every_seconds` | 60 or more. Required only for `interval`. |
| `at` | Timezone-aware instant. Required only for `once`. |
| `timezone` | IANA name used for cron occurrences. Default `UTC`. |
| `misfire` | `fire_once` (default) or `skip`. |
| `misfire_grace_seconds` | 0 to 86400, default 300. |
| `enabled` | Default true. |
| `event` | Event fired into new instances. Default `scheduled`. |
| `payload` | Context payload for the fired event. |

A late fire beyond the grace period either fires with `misfired: true` and
`lateness_seconds`, or advances without firing and writes audit
`schedule.misfire_skipped`. Cron occurrences in a spring-forward gap fire
at the first valid instant after the gap; fall-back overlaps fire once at
the first occurrence. Interval triggers add UTC seconds and ignore DST.

Sweep execution is gated by `scheduler.enabled`; arming and cancellation
envelopes are emitted regardless. See [Scheduler](scheduler.md) for the
persistence model and flag details.

## Runtime behaviour

When a fire is blocked, the engine returns a `FireBlocked` value with:

- `reason`: one of `gate_blocked`, `guard_blocked`, `no_matching_transition`,
  `timer_pending`, `awaiting_timer`, `awaiting_signal`, or
  `awaiting_subworkflow`. The three `awaiting_*` reasons mean the instance is
  in a wait state and the event is not the one it waits for.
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
`pnpm run gen:check` to confirm the generated file is current. The full gate
runs both `pnpm types:check` and `pnpm runtime-schemas:check`, so drift fails
CI.

## Keeping this document accurate

`python/flowforge-core/tests/unit/test_dsl_schema_sync.py` fails if the JSON
schema's state kinds, gate kinds, effect kinds, or object fields diverge from
the pydantic models. Status tables in this document are not checked by a test.
When you add or remove a kind, update the status table in the same change.
