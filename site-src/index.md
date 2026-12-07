# FlowForge

A portable workflow framework for regulated, multi-tenant applications.
Define a process once, generate the host application around it, and run it
with an I/O-free engine you can audit and replay.

## Why this project exists

Business workflows tend to rot into scattered service code. The rules that
decide who approves a claim, when an SLA breaches, and what gets audited end
up spread across controllers, cron jobs, and queue consumers. Answering
"why did this case end up here?" becomes an archaeology exercise.

Developer-first workflow engines give you durable execution but leave the
product surface to rebuild. Low-code suites give you screens but tie your
process to a vendor runtime. Regulated teams need both: deterministic,
replayable execution and an application they can own.

Flowforge separates those concerns:

- **Declarative.** A workflow is one JSON document, validated before any
  instance runs.
- **Portable.** The core imports no database, HTTP client, or message bus.
  Fifteen host-wired ports define the boundary.
- **Deterministic.** Frozen expression operators, two-phase fire, and
  byte-identical generation make behaviour reproducible and reviewable.
- **Verifiable.** Conformance, ratchets, and cross-runtime parity gate every
  change.

## What you can build

![FlowForge visual workflow editor](../docs/screenshots/visual-editor.png)


- A claims, permitting, or hiring application generated from a JTBD bundle.
- A durable state machine with fork/join, timers, SLAs, escalation,
  sub-workflows, human tasks, and governed AI steps.
- An operator console with task inbox, audit trail, process mining, custom
  KPIs, and risk estimates.
- A tenant-scoped HTTP service with Postgres, RLS, hash-chained audit, and
  OIDC federation.
- An installable mobile task app with an offline action queue.

## Where to go next

- [Quickstart](quickstart.md) to scaffold and run an example.
- [Workflow DSL reference](../docs/workflow-dsl-reference.md) for the definition format.
- [JTBD user guide](../docs/jtbd-user-guide.md) to describe the job before generating code.
- [Process intelligence](../docs/process-intelligence.md) to mine and measure the running process.
- [Self-hosting](../docs/saas-deployment.md) to run it on your own infrastructure.
