# pgflow review (notes for FlowForge)

Date: 2026-12-05  
Sources reviewed:
- https://www.pgflow.dev/
- https://www.pgflow.dev/concepts/
- https://www.pgflow.dev/concepts/how-pgflow-works/
- https://www.pgflow.dev/concepts/map-steps/
- https://www.pgflow.dev/reference/configuration/

## What pgflow is

pgflow is a Postgres-native workflow engine (Supabase-oriented) with three layers:
- **DSL (TypeScript):** declarative flow/step definition (`.step()`, `.array()`, `.map()`, `dependsOn`).
- **SQL core:** orchestration/state in Postgres (what runs when, dependencies, retries/state).
- **Worker/Edge runtime:** executes handlers; handles polling/heartbeats/lifecycle.

Key properties:
- DAG step model (dependency-driven parallelism), not a general human/gated state machine.
- Start flows from SQL/RPC/triggers/cron/client; SQL-first observability.
- Startup compilation/verification of flow definitions.
- Step execution config separated from worker runtime config (retry/backoff/delay/timeout vs concurrency/polling/connections).
- Realtime progress/client API.

## Notable capabilities

### 1) Map/array fan-out semantics
- `.array()` produces an array; `.map()` processes one element per task.
- Independent retries per task/item (one failing item does not rerun successful items).
- Order-preserving aggregation by task index.
- Empty-array cascade completes deterministically as `[]`.
- Type violation (non-array to map) fails the run.
- Handler receives the item (plus context for flow input) to keep tasks focused.

### 2) Operational model
- Automatic retries with backoff/delay per step.
- Worker lifecycle concerns: polling, heartbeats, restart behavior.
- Clear failure/termination taxonomy (failed/skipped/cancelled/stalled) and recovery guidance.
- SQL-observable state (tables are the source of truth).

### 3) DX model
- Minimal trigger/start surface (`start_flow` SQL / client / trigger / cron).
- "No boilerplate" over queue/cron/worker wiring.
- Definition-time validation + runtime execution separation.

## FlowForge fit (what to incorporate)

FlowForge is state-machine/gate/RBAC/audit-first and portable (Python+TS, hexagonal ports). Adopt pgflow's operational/DX patterns without replacing FlowForge's governed transition model.

### High-value, compatible

1. **Implement real fan-out (`fork_items` / parallel map) with pgflow-like guarantees**
   - One work item = one retryable task/message.
   - Per-item retry counter; isolated failure handling.
   - Order-preserving aggregation; explicit join semantics.
   - Empty-array -> deterministic completion; type/shape violation -> explicit failure.
   - Full audit/outbox events per item/task.
   - *FlowForge touchpoints:* DSL/state kinds, engine fire/saga, outbox worker, conformance tests.

2. **Declarative execution policy in DSL (step/transition/effect)**
   - Add retry/backoff/timeout/delay/jitter options with safe defaults.
   - Separate *definition policy* from *worker runtime config*.
   - Surface policy in validation, simulation, and admin UI.
   - *FlowForge touchpoints:* DSL schema, compiler/validator, outbox/worker, docs.

3. **Startup definition verification / compile check**
   - On worker/API startup (or CI): verify deployed defs match compiled/registered defs (hash/version), reject unsupported kinds/effects/gates.
   - Fail fast on drift; expose `flowforge verify` CLI.
   - *FlowForge touchpoints:* CLI, registry, FastAPI startup, CI.

4. **SQL-first observability pack**
   - Productize queries/views for run timeline, blocked reason, gate denials, retries, per-step duration, stuck instances, outbox lag/dead letters.
   - Add admin/API endpoints and dashboard cards.
   - *FlowForge touchpoints:* SQLAlchemy/audit/outbox models, FastAPI admin, CLI.

5. **Structured "why blocked / what's next" runtime explainability**
   - Engine/API should return structured block reasons: no transition, guard false, permission denied, missing token, timer pending, terminal, max steps.
   - Include available next events/transitions and required gates/roles.
   - *FlowForge touchpoints:* engine fire/gates, runtime API, designer simulation (partially prototyped).

6. **Unified start/fire contract across entrypoints**
   - Same idempotent contract for HTTP, SQL job, cron, webhook, internal worker.
   - Require/propagate tenant, principal, idempotency key, correlation/trace ids.
   - *FlowForge touchpoints:* FastAPI, outbox, tenancy/RBAC/audit ports.

7. **Realtime progress/event stream**
   - WS/SSE projection for state changes, task retries, gate denials, terminal outcomes.
   - Driven from outbox/audit events (not ad-hoc).
   - *FlowForge touchpoints:* FastAPI WS, outbox/audit, runtime-client.

8. **Worker lifecycle hardening**
   - Leases/visibility timeout, heartbeats, stalled-task recovery, controlled restart.
   - Explicit task/run terminal taxonomy and metrics/alerts.
   - *FlowForge touchpoints:* outbox worker, metrics port, observability.

### Adapt with care

9. **DAG authoring view (optional)**
   - Provide a DAG/step builder that compiles to FlowForge state-machine DSL for automation workflows.
   - Do not replace FlowForge core semantics (guards, RBAC gates, human review, compensation, audit).

10. **Typed execution context**
    - Expose stable context (flow input, deps/output, tenant/principal, trace ids, ports) to handlers/adapters.
    - Keep core deterministic and port-abstracted; no platform-specific coupling.

11. **Cross-runtime startup verification**
    - Verify Python/TS parity for DSL/evaluator behavior during startup/CI (extends existing parity fixture).

### Avoid

- Supabase-only coupling in core (Edge Functions/pgmq/pg_cron specifics). Implement as adapters.
- Replacing governed state-machine semantics with pure DAG-only execution.

## Suggested priority

1. Runtime explainability (`why blocked` / next allowed events) in engine + API + designer.
2. Execution policy schema + validator + worker semantics.
3. Fan-out/map execution end-to-end (fork/join/map) with isolated retries.
4. Observability pack (SQL views, CLI, dashboard).
5. Definition verification command/startup check.
6. Realtime event stream adapter.

## Status against the code (2026-12-05)

The recommendations above were written before these features landed. The table
records what the repository does now. "Not assessed" means this pass did not
check it.

| # | Recommendation | Status | Where |
|---|---|---|---|
| 1 | Fan-out (`fork_items`, parallel map) | Done, scoped | Parallel map runs one token per item and joins them, with results recorded at each index in `context.__map__` (`engine/fire.py`, `engine/map_items.py`). `fork_items` emits one outbox row per item, and a failed row retries alone. In-engine branches have no retry, by decision. A branch fire that fails after its token is consumed cannot be re-fired, because the post-mutation snapshot keeps the token consumed (code-review C5). |
| 2 | Declarative execution policy | Done, scoped | Workflow `execution` and effect `retry` both reach the envelope for `notify`, `fork_items`, `emit_signal`, and `http_call`. Effect `retry` overrides only the fields it sets. The worker uses `compute_backoff_seconds`: linear by default, exponential with `backoff_multiplier`, capped, with optional `jitter`. The validator warns when `retry` is set on an effect that emits no envelope. `execution.timeout_seconds` fails a fire that has run past its limit (`FireTimeoutError`, `engine/fire.py`). The check runs before the first audit or outbox write, so a timed-out fire records nothing and the instance is restored. Time spent inside those writes is not bounded, because cancelling mid-write could leave partial rows. Outbox dispatch keeps its own timeout. The HTTP route does not map `FireTimeoutError`, so hosts choose the status (504 fits). The designer simulation shows the run timeout and each effect's resolved policy. There is no separate admin screen. |
| 3 | Startup definition verification | Done | `definition_fingerprint` (`dsl/fingerprint.py`). `mount_routers(expected_fingerprints=...)` fails startup on drift, an unpinned deployed definition, or a pin with no definition behind it. `flowforge verify` is unchanged. There is no command yet that prints pins. |
| 4 | SQL-first observability | Done for derivable views | `docs/sql/flowforge_observability_views.sql` covers run timeline, per-state durations, stuck instances, outbox lag, retries, dead letters, and the audit timeline. Blocked fires are persisted as `wf.<key>.blocked` audit events by `fire_and_commit`, and the audit timeline shows them. Hosts without an audit sink lose them. |
| 5 | Why-blocked explainability | Done in engine and API | `FireBlocked` carries `reason`, `available_events`, and `gate_denials`. The FastAPI fire response exposes it as `blocked`, and the SQL store persists it as a `wf.<key>.blocked` audit event. The designer simulator uses the engine's `no_matching_transition` reason. Its `max_steps` and `terminal` reasons have no engine equivalent. |
| 6 | Unified start and fire contract | Done for in-repo entry points | `FireRequest` and `fire_request` (`engine/request.py`) require an idempotency key. Applied keys are kept in the instance context, bounded to 256. HTTP events, timer, SLA, and hibernate wakes all use it. The repo has no cron, SQL, or webhook entry point. Replay and the CLI simulator call `fire` directly, which is intended. |
| 7 | Realtime progress stream | Done for the outbox path | Each applied transition writes a `wf.state_changed` envelope in the same transaction, from every entry point. `state_change_handler` (`flowforge_fastapi/realtime.py`) publishes it to the hub. The HTTP route also publishes directly with the same `seq`, so subscribers dedupe on `(instance_id, seq)`. Hosts must register the handler on the outbox worker. The in-memory router path writes no envelope. |
| 8 | Worker lifecycle hardening | Done | Leases are renewed by a heartbeat while a handler runs. Expired leases are reclaimed. Outcomes are dispatched, retried, dead, or no-handler, and each outcome and dispatch latency goes to the metrics port. `run_once(stop_event=...)` stops claiming, finishes the current row, and returns unstarted rows to `pending` at once, so a restart does not wait for lease expiry. |
| 9 | DAG authoring view | Done, scoped | `compile_chain` (`dag.py`) compiles a linear dependency chain into a validated definition that runs to its terminal state. It rejects fan-out, joins, cycles, and disconnected nodes, and names the DSL state to use. Branching is written in the DSL, by decision. |
| 10 | Typed execution context | Done | `ExecutionContext.from_envelope` exposes tenant, instance, correlation, JTBD provenance, execution policy, actor, and trace ID. Both the state-change envelope and every effect envelope carry the actor and trace ID. |
| 11 | Cross-runtime startup verification | Done, scoped | Python: `operators.json` lists the shared operators. `verify_expression_parity` runs in FastAPI startup and fails on drift. A test requires every name to have a case in `expr_parity_v2.json`. TypeScript: `EXPRESSION_OPERATORS` is pinned to the same manifest by its test suite, not at runtime, because the renderer has no startup phase. |

Priority order from the list above, updated: items 1 and 2 are the ones with
open gaps that block the DSL from being used as documented. The full DSL status,
including kinds the validator still rejects, is in
[workflow-dsl-reference.md](workflow-dsl-reference.md).
