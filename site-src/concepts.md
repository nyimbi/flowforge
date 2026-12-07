# Core concepts

Four ideas explain most of Flowforge's design.

## Jobs-to-be-done bundles

A JTBD bundle is the product-level description of work: who performs it,
what triggers it, what data and documents it needs, which approvals and SLAs
apply, and what compliance regime it sits under. It is JSON or YAML and is
validated against a closed schema, so misspelled keys fail early.

The [JTBD user guide](../docs/jtbd-user-guide.md) covers the grammar and the
authoring loop.

## Workflow definitions

A workflow definition is a JSON state machine. States declare what the
instance waits for; transitions declare which event moves it, under which
guards and gates, and which effects run when it fires. The compiler rejects
unreachable states, dead ends, duplicate priorities, and unsupported kinds
before any instance runs.

The [workflow DSL reference](../docs/workflow-dsl-reference.md) is the complete
reference for every field and kind.

## I/O-free core and ports

The engine imports no database, HTTP client, or message bus. It calls
fifteen ports instead: tenancy, RBAC, audit, outbox, documents, money,
settings, signing, notifications, RLS, entity registry, metrics, tasks,
grants, and tracing. Hosts wire those ports to their own infrastructure, or
to the adapters shipped in the repository.

That boundary is why the same definition can run in a simulator, a replay
job, a FastAPI service, and a generated host application.

## Two-phase fire

Phase one evaluates guards, checks gates, and chooses exactly one
transition. Phase two commits effects, saga steps, outbox envelopes, audit
records, and a snapshot as a unit. A phase-two failure restores the
pre-fire snapshot. Concurrent fires on one instance are rejected, which
keeps history linear and replay deterministic.

The practical consequence: you can explain any state transition from the
event log, and you can reproduce it in Python or TypeScript with the same
result.
