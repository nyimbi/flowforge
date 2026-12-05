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
