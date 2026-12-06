# SOTA parity specs

These specs turn the approved plan (`docs/plans/sota-parity-plan.md`) into work an engineer can build without making product or technical decisions. Every decision is already made and recorded in `decisions.md`. Each milestone file gives the code to write: file paths, signatures, table definitions, state machines, named tests with expected values, acceptance checks, and commit order.

If a spec and the summary plan disagree, the spec wins. If a spec and `decisions.md` disagree, `decisions.md` wins and the spec is wrong. Report the conflict in the pull request. Do not resolve it by choice.

## Reading order

1. `decisions.md`: every rule, with an ID. Read all of it once.
2. `M0-foundations.md`: corrections, research notes, the designer and engine adapter.
3. `M1-scheduling-sla-escalation.md`: the timer and schedule base that M2, M3, and M5 use.
4. `M2-human-task-inbox.md` and `M3-subworkflows.md`: either order, both need M1.
5. `M4-modeller.md`: needs the node kinds from M1 to M3.
6. `M5-ops-console-operator.md`: needs M1 and M2.
7. `M6-ai-design.md`: needs only M0.
8. `M7-ai-execution.md`: needs M2 and M6.

## Status

| Milestone | Depends on | Blocks | Status |
|---|---|---|---|
| M0 Foundations | none | all | done |
| M1 Scheduling, SLA, escalation | M0 | M2, M3, M5 | done |
| M2 Human task inbox | M0 (M1 for due times) | M5, M7 | done |
| M3 Sub-workflows | M0, M1 | M4 | done |
| M4 Modeller | M0, M1, M3 | none | done |
| M5 Ops console and operator | M1, M2 | none | done |
| M6 AI design assist | M0 | M7 | done |
| M7 AI execution | M2, M6 | none | done |

Update this table in the same commit that finishes a milestone. Use the words "not started", "in progress", or "done".

## Migration numbers

Alembic revisions are numbered in the order they land. Check with `ls` before you create one, because another branch may have taken the number.

| Revision | Milestone | Tables |
|---|---|---|
| `r1_initial` | existing | core tables |
| `r2_workflow_tasks` | existing | `workflow_tasks` |
| `r3_scheduler_timers` | M1 | `workflow_schedules`, `workflow_timers`, `workflow_escalation_runs`, `workflow_schedule_fires` |
| `r4_human_tasks` | M2 | `human_tasks`, `human_task_candidates`, `human_task_delegations` |
| `r5_subworkflow_links` | M3 | `workflow_instance_links` |
| `r6_metrics_rollup` | M5 | `workflow_metrics_rollup` (and the terminal index, if missing) |
| `r7_ai_calls` | M7 | `ai_calls` |
| `r8_outbox_dedupe` | M1/M7 | unique outbox dedupe key |
| `r9_subworkflow_closed_at` | M3 | `closed_at` on subworkflow links |
| `r10_outbox_updated_at` | M5 | `updated_at` on outbox |

## Feature flags

| Flag | Default | Milestone | Turns off |
|---|---|---|---|
| `scheduler.enabled` | false | M1 | schedule and timer sweeps |
| `tasks.enabled` | false | M2 | task router, inbox |
| `subworkflows.enabled` | true | M3 | new spawns (existing links finish) |
| `ops.enabled` | false | M5 | `/ops/*` routes and console actions |
| `ai.enabled` (per tenant) | false | M6, M7 | every model call, the draft endpoint, the AI panel |

## Glossary

- **Phase 2**: the second half of `fire()`, where the engine commits effects, audit, and outbox envelopes. A failed fire leaves no envelope behind (G-03).
- **Outbox envelope**: a row describing a side effect the engine wants done, such as a task, a timer, or a model call. A worker performs it later. Each envelope has a `dedupe_key`.
- **Dedupe key**: a deterministic string that makes a side effect run once even when it is delivered twice (G-05).
- **FireRequest**: the input to one workflow advance: `event`, `tenant_id`, `idempotency_key`, `payload`, `principal`. It lives in `python/flowforge-core/src/flowforge/engine/request.py`.
- **Sweep**: a periodic query that claims due rows (`FOR UPDATE SKIP LOCKED`) and emits envelopes for them.
- **Misfire**: a scheduled run that is due but late beyond its grace window (S-08).
- **SLA clock**: `calendar` (wall time) or `business` (working time under a calendar) (S-17).
- **Escalation ladder**: an ordered list of escalations on one state, each with a level and a delay (S-19).
- **Candidate**: a principal allowed to claim a human task, captured when the task is created (T-03).
- **Delegation**: a time-boxed right for one principal to act on another's task (T-08).
- **Rollup**: an hourly aggregate of `workflow_events` by state (O-02).
- **Dwell**: how long an instance sat in a state, from entry to the next event.
- **Stuck instance**: an open instance idle much longer than its state normally takes (O-04).
- **Recorded AI call**: a model result stored in `ai_calls` with its output. Replay uses it instead of calling a model (AX-07).

## How to build a unit

Every unit in every milestone follows the same steps.

1. Read the unit in the milestone file, and the decision IDs it cites.
2. Write the failing tests named in the unit first. Run them and confirm they fail for the expected reason.
3. Write the code the unit describes. Use the file paths and signatures given.
4. Run the unit's tests until they pass, then run the package's full test suite.
5. Stage explicit paths only. Check `git diff --cached --stat`, then commit with the message given in the milestone's commit order.
6. Push. Do not batch several units into one push.

If a step in a unit cannot be done as written, stop and report it. Do not change the design to get past it. The spec owner changes the spec.

## Verification commands

From the repository root:

```bash
uv run pytest python/flowforge-core/tests -q
uv run pytest python/flowforge-sqlalchemy/tests -q
uv run pytest python/flowforge-fastapi/tests -q
uv run pytest python/flowforge-scheduler/tests -q
bash scripts/ci/ratchets/check.sh
make audit-2026-conformance-p0
bash scripts/check_all.sh
python3 ~/.claude/scripts/docs_qa.py --root docs --errors-only
```

From `js/` (pnpm workspace; run from inside `js/`):

```bash
pnpm --filter @flowforge/designer exec vitest run
pnpm --filter @flowforge/designer exec tsc --noEmit -p .
pnpm --filter @flowforge/host-test exec playwright test
```

Postgres tests read `FLOWFORGE_TEST_PG_URL`. Each test creates and drops its own scratch database (G-11).

## Definition of done

A milestone is done when all of these are true:
- Every named test in its files passes.
- Each canary named in the milestone was shown to fail once, and the failing output is in the pull request.
- The verification commands above pass.
- The docs listed in its acceptance criteria exist, and docs-qa reports zero errors.
- The status row above says "done".

## Ground rules that apply everywhere

- No em dashes or en dashes in any file, commit message, or pull request (G-16).
- No AI attribution in commits or pull requests.
- Python uses tabs and Pydantic v2. New IDs are UUID7 strings (G-06).
- Core stays I/O-free (G-02).
- The DSL schema file is edited by hand with every model change (G-10).
- Migrations are new revisions. Applied revisions are never edited (G-09).
