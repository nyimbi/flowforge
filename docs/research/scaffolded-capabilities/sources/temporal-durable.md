# Temporal durable execution

- URLs: https://docs.temporal.io/workflow-execution/event , https://docs.temporal.io/durable-execution
- Fetched: 2026-12-07
- Claim: append-only event history is the recovery source of truth; idempotency keys, inbox/outbox and compensation coordinate side effects with recovery.
- Excerpt: "The Temporal Service tracks the progress of each Workflow Execution by appending information about Events... essential for providing Durable Execution, since it enables the Workflow Execution to recover from a crash and continue making progress."
