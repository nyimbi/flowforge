# Plan: close the SOTA gaps and lead on guarantees

> Binding specs: `docs/plans/sota-parity/README.md`. Where this summary and those specs differ, the specs win.

## Context

`docs/sota-research.md` (2026-06-15) lists flowforge as absent or roadmap on AI execution, scheduling, the human task inbox, escalation and SLA, a drag and drop modeller, real-time monitoring, and operator UI. A review of the repo against that document showed it is partly stale and partly wrong, which changes what is worth building:

- **Stale (already built):** sub-workflow entry (`engine/fire.py::_enter_subworkflow`), `parallel_map`, `timer`, `signal_wait`, `hibernate` kinds, a designer with palette drag and drop, a flowchart view with two routers, a form builder, a diff and a scenario runner, and a dashboard with tenant and workflow scope plus a WebSocket state stream (`flowforge_fastapi/dashboard.py`, `realtime.py`).
- **Wrong in the document:** `TaskTrackerPort` is a one-method ops note hook (`create_task(kind, ref, note)`), so it has no assignee, claim, or completion model. The `workflow_tasks` table holds ops notes, not human tasks.
- **Found during exploration:**
  1. `Escalation`, `EscalationAction`, and `Sla.warn_pct` exist in the DSL, but nothing executes escalations. Only `check_sla_breaches` fires a bare `sla_breach` event from a host-supplied candidate list.
  2. Timers are pure functions (`engine/timers.py`) that the host must drive. There is no scheduler, no cron start, no persisted schedules, and no timer table.
  3. The designer edits a different dialect than the engine runs: it uses `sla.due_in` and per-state `escalation`, lacks `parallel_map` and `hibernate`, and has no editor for `timer_seconds`, `subworkflow_key`, or `signal_name`. `flowforge-types` mirrors the engine DSL, but the designer does not use it and has no adapter.
  4. "AI assist" today is `flowforge ai-assist`, which prints a prompt for external use. No code calls an LLM. There is no `ai_call` effect.

"Better than SOTA" in this plan means measurable, framework-tier guarantees competitors do not give (atomic rollback, signed audit of every action, deterministic replay and simulation, byte-stable output), plus parity on the features buyers check. It does not mean beating every competitor on every row, which the matrix itself rules out.

## Decisions I made (redirect any that are wrong)

1. **Adapter over dialect switch.** Add a round-trip adapter between the designer model and the engine DSL, then converge on `flowforge-types` later. A hard switch would break every designer test and harness fixture at once.
2. **LLM calls are async effects with recorded results.** Not inline in the Phase 2 commit. Replay and simulation use the recorded output, which keeps the engine deterministic.
3. **New packages only where the ports demand them:** `flowforge-scheduler` (Postgres sweep and leader lock), `flowforge-ai` (provider adapter), `@flowforge/ops-console` (dashboard and operator UI, React). Core stays I/O-free. New ports are added to `PORT_NAMES` with conformance updates.
4. **BPMN: import and export of a subset, not full BPMN.** User task, service task, gateways, timers, call activity, with a fidelity report. It does not execute BPMN.
5. **Human tasks get their own table and port**, separate from ops notes. `workflow_tasks` stays as it is.
6. **Strategic-package gate:** the new packages ship as strategic packages only after the existing publish checks pass. The 30 `package=false` JTBD domain packages are untouched.

## Workstreams and order

Order follows dependencies: foundations, then shared timer infrastructure, then tasks, then everything that reads them.

```
M0 foundations -> M1 scheduling + SLA/escalation -> M2 task inbox
                                                 -> M3 sub-workflows
M0 -> M4 modeller ------------------------------> uses M1..M3 node types
M1, M2 -> M5 dashboard + operator UI
M0 -> M6 AI design assist -> M7 AI execution (uses M2 for review gates)
```

### M0. Foundations

- **Research docs** per the project rule: `docs/research/<slug>/README.md` with sources archived in `sources/` and cited in `sources/INDEX.md` (Temporal Schedules, Step Functions, Camunda timer and user task, Flowable, ProcessMaker; misfire semantics, parent close policy, WCAG 2.2 SC 2.5.7 dragging).
- **Designer and engine adapter:** `js/flowforge-designer/src/dslAdapter.ts` converts both ways between the designer model and the engine DSL (`from_state`/`to_state`, `Sla{warn_pct,breach_seconds,pause_aware}`, workflow-level `escalations`). Extend designer types with `parallel_map`, `hibernate`, `timer_seconds`, `subworkflow_key`, `signal_name`. Property: `toDsl(fromDsl(x))` is byte-stable on every JTBD fixture. Reuse `js/flowforge-types/src/workflow_def.ts`.
- **Alembic revisions** (never edit applied ones): `workflow_schedules`, `workflow_timers`, `human_tasks`, `workflow_instance_links`, `workflow_metrics_rollup`, `ai_calls`. Index on `due_at` and `(tenant_id, status)`.
- **Refresh `docs/sota-research.md`:** fix the stale rows, relabel STRENGTH as "leads" or "parity", correct the `TaskTrackerPort` claim, cite absence claims or drop them.

### M1. Scheduling, SLA, and escalation (shared timer infrastructure)

**Scheduling**
- DSL: `WorkflowDef.triggers` with kinds `cron`, `interval`, `once`, each with `timezone` and `misfire` policy (`skip`, `fire_once`, `catch_up` with a cap).
- Core (I/O-free): pure schedule evaluation, `next_fires(spec, after, n)`, DST rules. Reuse `engine/timers.py` helpers and `hibernate.py` wake logic.
- `python/flowforge-scheduler` (new): Postgres sweep using `SELECT ... FOR UPDATE SKIP LOCKED`, leader-free so any worker can run it. Idempotency key `sched:{id}:{fire_at}`. Fires through `engine/request.py::fire_request`. Also wakes `timer`, `hibernate`, and `signal_wait` timeouts.
- Metrics through `MetricsPort`: schedule lag, misfires, duplicates suppressed.
- Designer: trigger editor with a next-five-fires preview and DST warnings.

**SLA and escalation**
- `engine/escalation.py` (new): executes `workflow.escalations` on `sla_warn` and `sla_breach`. Actions become a `Literal` (`notify`, `reassign`, `delegate`, `fire_event`, `raise_priority`, `create_ops_task`). Add `level` and `after_seconds` for ladders. Enforce `cooldown_seconds` with a persisted `last_escalated_at`.
- SLA clock: store `due_at` on the task or timer row so the sweep is an indexed range scan, not a candidate list from the host. Honour `pause_aware` during `hibernate` and `signal_wait`. Use the existing `business_calendars` table for business-time deadlines.
- Replace `check_sla_breaches` candidate input with the indexed query. Keep the old signature as a thin wrapper.

### M2. Human task inbox

- Port `TaskInboxPort` (core ABC): `create`, `claim`, `release`, `reassign`, `delegate`, `complete`, `list`. Optimistic concurrency with a `version` column so two claims cannot both win.
- Engine: entering a `manual_review` state with `form_spec_id` creates a task in Phase 2, so creation rolls back with the snapshot. Completion validates the payload against the form spec, then fires the event.
- Candidates come from `RbacResolver.list_principals_with`. Delegation uses the existing grants port (`ports/grants.py`).
- API: `/tasks` router in `flowforge-fastapi` (mine, group, all; claim, release, reassign, complete, comment) plus a WebSocket stream reusing `ws.py`.
- UI: `@flowforge/ops-console` inbox view: faceted filters, saved views, SLA chips, bulk actions, keyboard-first, responsive for mobile. Task form rendered by the existing `FormRenderer` from `flowforge-renderer`.
- Every action writes a signed audit event.

### M3. Sub-workflows

- Exists: `_enter_subworkflow`, `SubworkflowHandle`. Missing: first-class child storage, so add `workflow_instance_links`.
- Input and output mapping in the DSL. Pin the child definition version at spawn.
- Parent close policy (`terminate`, `abandon`, `request_cancel`). Failure propagation into saga compensation. Depth limit. Child timeout. Tenant and RBAC inheritance.
- Map-of-children by combining `parallel_map` with `subworkflow`.
- Parent and child tree in the dashboard. Designer node with a definition picker (from `/defs`), mapping editor, and an open-child drill-down.

### M4. Drag and drop visual modeller

Already there: palette drag and drop (`Designer.tsx` `onDrop`), ReactFlow canvas, flowchart view, property panel, form builder, validation, diff, undo and redo.
- Palette exposes every engine kind, not four: fork, join, map, timer, signal wait, subworkflow, hibernate, terminals, gate.
- Kind-aware property editors and validation (a fork needs a join, a timer needs `timer_seconds`).
- Drop a node onto an edge to splice it in. Drag to connect with live validation.
- Auto-layout, snap, align and distribute, copy and paste, minimap, swimlanes from `State.swimlane`, collapse subflows.
- **Non-drag alternative for every drag action** (WCAG 2.2 SC 2.5.7): keyboard add, connect, and move.
- BPMN subset import and export with a fidelity report.
- Live overlay of validation errors and the simulated path on the canvas.

### M5. Real-time dashboard and operator UI

- Package `@flowforge/ops-console` (React) hosts the dashboard and the operator views. The designer's overview tab embeds a widget from it.
- Data: hourly rollups in `workflow_metrics_rollup` so overview cost does not grow with history. Add stuck-instance detection, per-state dwell time and a bottleneck view from `workflow_events`, throughput, and SLA compliance.
- Live: reuse `realtime.py` `wf.state_changed` with `seq`. Client reconnects with backoff and resyncs from `seq` so no event is missed or double-counted.
- Role views: executive, manager, operator, with Summary to Process to Instance drill-down.
- **Operator actions** (`/ops/*`, operator role only, each idempotent and audited): retry a failed fire, replay from snapshot, force a transition with a mandatory reason, suspend, resume, cancel, edit context with a diff, requeue dead-letter outbox rows, release from `workflow_instance_quarantine`, bulk actions with a dry-run preview.
- Every operator action runs as a two-phase fire, so it rolls back on failure and writes a signed audit event.

### M6. AI-assisted design

- Designer panel: describe a process, get a proposed `WorkflowDef` **diff** (never a silent replace), shown in the existing `DiffViewer`. Output is JSON validated against the DSL schema, then `validateWorkflow` and generated scenarios through `runScenarios`.
- Suggestions as lint with a one-click fix: missing error paths, unreachable states, SLA and escalation proposals.
- Extend `jtbd-generate` with `--ai-draft`. Provenance (model id, prompt hash) recorded in the spec. AI output is input to generation, so byte-identical regen is preserved.

### M7. AI execution

- `ai_call` effect kind: model, prompt template, input mapping, output JSON Schema, timeout, retry (existing `RetryPolicy`), cost guard (max tokens and cost), `on_error`.
- Port `AiPort` (core ABC, `complete(request) -> AiResult` with usage). Adapter package `flowforge-ai` with an Anthropic provider and a generic OpenAI-compatible HTTP provider (covers LiteLLM).
- Execution: Phase 2 records an outbox request and the instance waits. The result returns as a signal with an idempotency key. Replay and the simulator use the recorded result. Tests mock only the LLM, per project rules.
- Review gate: `review: required` creates a human task (M2) with the output prefilled.
- Governance: per-tenant model allow-list and budget through the settings port, PII redaction hook, prompt and response stored by hash (optionally encrypted), token and cost metrics, kill switch.
- Agentic steps (`agent` state with a tool allow-list mapped to events and effects, bounded steps) are a follow-on after M7 and are out of scope for this plan.

## Targets for "better than SOTA" (each becomes a benchmark or CI gate)

| Area | Target |
|---|---|
| Scheduling | p99 fire lag under 1 s at 10,000 schedules; zero duplicate fires under concurrent sweepers |
| SLA | Breach detected within one sweep interval; ladders and business time covered by deterministic virtual-clock tests |
| Task inbox | p95 list under 150 ms at 100,000 open tasks; no double claim under concurrent claims |
| Sub-workflows | Parent close policy and version pin tested; tree view for depth 5 |
| Modeller | `toDsl(fromDsl(x))` byte-stable on all fixtures; every drag action has a keyboard path |
| Dashboard | Overview under 200 ms with rollups; live update p95 under 1 s; no lost events across reconnect |
| Operator UI | Every action rolls back on failure and writes signed audit |
| AI | Recorded-result replay is byte-identical; cost guard enforced before the call |

## Project rules that apply

- TDD order from `~/src/pjs/CLAUDE.md`: tests of current behaviour, failing tests for the new design, implement, full pass, dedupe, then `docs/` and `examples/`.
- Gates on every PR: ratchets (no f-string SQL, `hmac.compare_digest`, no `except Exception: pass`), the conformance invariants, and the signoff checklist.
- Core stays I/O-free. Adding ports updates `PORT_NAMES`, the conformance tests, and every doc that states the port count.
- JTBD generation output stays byte-identical. New DSL fields get schema, generator, and fixture updates together. Adding an expression operator would also need the cross-runtime fixture, but none is planned.
- Python uses tabs, Pydantic v2, UUID7 IDs. Closed packages keep their 100% coverage gate. Postgres tests use scratch databases only.
- Prose passes the humanizer skill and `docs-qa`. No em or en dashes. Small commits, pushed after each unit.

## Critical files

- Engine: `python/flowforge-core/src/flowforge/engine/{fire.py,timers.py,hibernate.py,sla_scheduler.py,subworkflow.py,signals.py,request.py}`, `dsl/workflow_def.py` and its JSON schema, `ports/tasks.py`.
- Persistence: `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/{models.py,task_tracker.py,alembic_bundle/versions/}`.
- API: `python/flowforge-fastapi/src/flowforge_fastapi/{dashboard.py,realtime.py,router_runtime.py,router_designer.py,ws.py}`.
- UI: `js/flowforge-designer/src/{Designer.tsx,store.ts,types.ts,PropertyPanel.tsx,routing.ts}`, `js/flowforge-renderer`, `js/flowforge-runtime-client`, `js/flowforge-types`.
- CLI: `python/flowforge-cli/src/flowforge_cli/commands/{ai_assist.py,jtbd_ai_draft.py}`.

## Verification

- Per milestone: `uv run pytest python/<pkg>/tests -q`, `bash scripts/ci/ratchets/check.sh`, `make audit-2026-conformance-p0`, then `bash scripts/check_all.sh`. JS: `pnpm exec tsc --noEmit` and `pnpm exec vitest run` from `js/flowforge-designer` and `js/flowforge-host-test`.
- Scheduling and SLA: virtual-clock tests, a concurrent-sweeper test on a scratch Postgres, and a DST test across a spring-forward boundary.
- Inbox: a concurrent-claim test that asserts exactly one winner.
- Modeller and UI: Playwright against the host test app (`js/flowforge-host-test`), axe zero violations, keyboard-only run of every drag action, and a manual screen-reader pass using the existing checklist.
- Dashboard: reconnect test that drops the socket and asserts no event loss via `seq`.
- AI: record then replay and assert byte-identical results. The LLM is mocked and nothing else is.
- Every canary: each gate is shown to fail once before it is trusted.

## First actions on approval

1. Save this plan to `docs/plans/sota-parity-plan.md`, humanized, and pass `docs-qa`.
2. Start M0: the research docs, then the adapter with its round-trip tests.
