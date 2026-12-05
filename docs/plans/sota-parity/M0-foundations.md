# M0: Foundations

Status: not started. Depends on: nothing. Blocks: every later milestone.

Read `decisions.md` first. Every rule below cites a decision ID where one applies.

## Goal

Correct the reference document, record the research every later milestone relies on, and build the designer-to-engine adapter so that the designer and the engine speak one DSL. No user-visible feature ships in M0.

## Work units (commit each one separately)

### U0-1. Correct the SOTA document

File: `docs/sota-research.md`. Edit only the rows named here. Do not change competitor ratings, which are unverified in this review and are handled in U0-2.

**Matrix rows.** The row numbers below are the line numbers in the current file. Re-read the file before editing, because line numbers move.

| Line | Capability | Set flowforge column to | Gap column to |
|---|---|---|---|
| 46 | Durable execution / long-running workflows | B | PARTIAL |
| 47 | Sub-workflow / child workflow invocation | B | PARTIAL |
| 49 | Visual BPMN 2.0 drag-and-drop modeler | B | PARTIAL |
| 52 | No-code / low-code form builder | B | PARTIAL |
| 60 | Real-time process monitoring dashboard | B | PARTIAL |
| 72 | Pre-built connector library (REST, DB, SaaS) | B | PARTIAL |
| 91 | Dead letter queue / error handling UI | R | PARTIAL (unchanged rating, gap text corrected) |

Reason for each, in one line, goes in a new "Corrections log" section at the end of the document:
- Line 46: engine has `timer`, `hibernate`, `signal_wait`, and `parallel_map` kinds (`python/flowforge-core/src/flowforge/dsl/workflow_def.py`). Not yet a durable scheduler (see M1).
- Line 47: `_enter_subworkflow` in `python/flowforge-core/src/flowforge/engine/fire.py` spawns child requests; the host creates the child. Not yet a first-class link (see M3).
- Line 49: designer palette drag and drop, ReactFlow canvas, flowchart view (`js/flowforge-designer/src/Designer.tsx`). BPMN import and export are not built (see M4).
- Line 52: `FormBuilder.tsx` exists in `js/flowforge-designer/src/`.
- Line 60: `python/flowforge-fastapi/src/flowforge_fastapi/dashboard.py` provides an overview and instance views; live state changes come from `realtime.py`. No rollups, no stuck detection, no operator actions yet (see M5).
- Line 72: `python/flowforge-connectors/src/flowforge_connectors/` ships GitHub, HubSpot, Slack, Stripe, Twilio, HTTP, Kafka, SQS, S3, SMTP, Postgres, and Redis connectors. The package's coverage config omits Kafka, SQS, S3, and SMTP from the closed-package gate. Coverage is partial, not absent.

**Summary lines.** Update the sentences in the Executive Summary and "Table Stakes Capabilities" that say these are absent or roadmap:
- Table stakes item 5 (sub-workflow): "partial, host-driven spawn; first-class links planned (M3)".
- Table stakes item 4 (durable execution): "partial, timers and hibernate exist; scheduler planned (M1)".
- Table stakes item 11 (monitoring dashboard): "partial, overview and live state; operator console planned (M5)".
- Table stakes item 10 (connector library): "partial, SaaS connectors shipped; catalogue breadth is the gap".
- Table stakes item 7 (versioning): unchanged.

**Strength labels (mechanical rule).** Replace each `STRENGTH` gap label with `LEADS` or `PARITY` using this rule:
1. Rank ratings: `P` = 3, `B` = 2, `R` = 1, `-` = 0.
2. Let `m` be the highest rank among the ten competitor columns.
3. If flowforge's rank is greater than `m`, write `LEADS`.
4. If flowforge's rank equals `m`, write `PARITY`.
5. If flowforge's rank is less than `m`, change the gap label to `CRITICAL` or `PARTIAL` by the existing rules, and record the row in the corrections log.

Rows where rank 3 or 2 appears only in competitor columns and flowforge is `B` are therefore `PARITY` or `PARTIAL`, not `STRENGTH`. The rule is mechanical so a junior engineer can apply it row by row without judgment.

**Differentiator text.** In "flowforge Strengths" and "Differentiators":
- Replace "35+ JTBD domain bundles" with "31 domain packages exist. 1 is published (`flowforge-jtbd-hub`). The other 30 are gated by `package = false` in their `pyproject.toml` until the rebrand or SME gates pass."
- Replace "200-tuple" with "263-case" (count in `tests/cross_runtime/fixtures/expr_parity_v2.json`, field `cases`).
- Every "no competitor has this" or "unique" sentence: either add a source in the Sources section or delete the sentence. Record each deleted sentence in the corrections log.

**Corrections log.** A new final section `## Corrections log` lists every edit above, with the old value and the new value.

Verification: `python3 ~/.claude/scripts/docs_qa.py --root docs --errors-only` returns zero errors.

### U0-2. Competitor claims

Every "Competitors with this capability" line and every competitor claim in the deep dives is unverified. Do not change them in U0-1. In U0-2:
1. For each claim in the Gap Analysis section, fetch the vendor's official documentation for that feature (use the `web-fetch` agent, or WebSearch then WebFetch).
2. Archive a copy of each page under `docs/research/sota-parity/sources/` as `<vendor>-<slug>.md`.
3. Record the citation in `docs/research/sota-parity/sources/INDEX.md`: title, URL, date fetched, the claim it supports.
4. A claim with no archived source is deleted or marked "unverified" in the document. Use the phrase "unverified" exactly.

Done when every remaining competitor claim in `docs/sota-research.md` has an INDEX row or the word "unverified".

### U0-3. Research notes

Create these files, each with sources, decisions, and rejected options:
- `docs/research/sota-parity-scheduling/README.md`: cron parsing library choice (croniter, S-03), misfire semantics (S-08, S-02), DST handling (S-09), comparison with Temporal Schedules and AWS EventBridge Scheduler (sources archived, U0-2 rule applies).
- `docs/research/sota-parity-tasks/README.md`: optimistic concurrency for claims (T-05), candidate snapshot (T-03), why delegation is a table not a grant (T-08).
- `docs/research/sota-parity-ai/README.md`: provider wire formats (AI-02), budget enforcement (AX-03), why results are recorded (AX-07).

Each README follows this template:

```
# <title>
## Question
## Sources (archived paths)
## Decisions (link decisions.md IDs)
## Rejected options (one line each, with reason)
```

Verification: docs-qa passes on `docs/research`.

### U0-4. Dependencies

- Add `uuid6>=2024.1` to `python/flowforge-core/pyproject.toml` (G-06). Core needs it for `new_id()` in `python/flowforge-core/src/flowforge/ids.py` (M7 U7-3 and M3 U3-3 use it inside the engine). Create `ids.py` in this unit with `def new_id() -> str: return str(uuid6.uuid7())` and a test `test_new_id_is_uuid7` that parses the value and checks version 7.
- Add `croniter` to `python/flowforge-core/pyproject.toml` (S-03). Pin to the version the lockfile resolves on the day of the change: run `uv add croniter` in `python/flowforge-core` and commit the lockfile.
- Verify the licence of the resolved `croniter` in `uv pip show croniter`. Record it in `docs/research/sota-parity-scheduling/README.md`.

Verification: `cd python/flowforge-core && uv run python -c "import croniter; print(croniter.__version__)"` prints a version.

### U0-5. Adapter (designer and engine)

Files:
- Create `js/flowforge-designer/src/dslAdapter.ts`.
- Create `js/flowforge-designer/__tests__/dslAdapter.test.ts`.
- Reference: `js/flowforge-types/src/workflow_def.ts` (engine shape), `js/flowforge-designer/src/types.ts` (designer shape).

Exports:

```ts
export function toEngine(designer: DesignerWorkflow): EngineWorkflow;
export function fromEngine(engine: EngineWorkflow): DesignerWorkflow;
export function parseIsoDuration(text: string): number;   // seconds; throws DurationError
export function formatSeconds(seconds: number): string;   // "PT<n>S"
export class DurationError extends Error {}
```

Behaviour:
- `parseIsoDuration` accepts `PT<n>S`, `PT<n>M`, `PT<n>H`, `P<n>D`, and combinations of `H`, `M`, `S` in that order, with an optional `D` before `T`. Anything else throws `DurationError`. Examples: `PT24H` gives 86400. `P1DT2H` gives 93600. `PT0S` gives 0 and is accepted.
- `formatSeconds(86400)` returns `PT86400S`.
- Designer `sla.due_in` maps to engine `sla.breach_seconds` (A-01). Designer `sla.warn_pct` maps to engine `sla.warn_pct` unchanged.
- Designer `escalation` on a state maps per A-03.
- `from` and `to` map to `from_state` and `to_state` (A-04).
- Unknown engine fields go into `extensions` (A-05).

Tests (names are exact):
1. `parses_iso_duration_forms`: each accepted form, plus `P1DT2H` and `PT0S`.
2. `rejects_unsupported_duration`: `PT1.5H`, `P1W`, `T1H`, empty string each throw `DurationError`.
3. `dsl_adapter_idempotent`: for every `examples/*/jtbd-bundle.json` file that contains a workflow definition, and for each designer sample in `fixtures.ts`: `toEngine(fromEngine(toEngine(x)))` deep-equals `toEngine(x)` after JSON canonicalisation (keys sorted). Use `JSON.stringify` with sorted keys. This is the corrected property (A-02).
4. `preserves_unknown_fields`: an engine field the designer does not know survives a round trip inside `extensions`.
5. `escalation_round_trip`: a designer per-state escalation becomes a workflow-level escalation with trigger `sla_breach` and state name, and back.
6. `from_to_renamed`: `from` becomes `from_state`.

Find the JTBD workflow definitions with `find examples -name '*.json' | xargs grep -l '"states"'` before writing the test, and record the list in the test file as a constant so the test does not glob at run time.

Verification: from `js/flowforge-designer`, `pnpm exec vitest run __tests__/dslAdapter.test.ts` passes, and `pnpm exec tsc --noEmit -p .` is clean.

### U0-6. Engine DSL fields that the adapter needs (no behaviour yet)

The adapter round trip needs the new engine fields to exist, because `fromEngine` must read them. Add them now with defaults that keep current behaviour unchanged:
- `WorkflowDef.triggers: list[Trigger] = []` (model defined in M1; in M0 add `triggers: list[dict[str, Any]] = []` as a placeholder that M1 replaces).
- `State.subworkflow_input`, `State.subworkflow_output` (dict, default `{}`), `State.subworkflow_close` (default `request_cancel`), `State.subworkflow_timeout_seconds` (default None), `State.signal_name` (exists).
- `Sla.clock` (default `calendar`), `Sla.calendar_key` (default None). The "required when business" validator comes in M1.
- `Escalation.level` (default 1), `Escalation.after_seconds` (default 0), `Escalation.repeat` (default false).
- `EscalationAction.kind` is narrowed to `notify`, `reassign`, `fire_event`, `create_ops_task` (S-19). The current code accepts any string; narrowing it breaks any existing def that uses `raise_priority`. Check first: `grep -rn raise_priority examples python js`. If found, fix those defs in this unit.
- `EffectKind` gains `ai_call` as a name only; `Effect.ai` defaults to None (M7 gives it behaviour). The engine rejects `ai_call` with an error until M7 (`NotImplementedError` with message `ai_call requires M7`). This keeps the gap explicit.

Edit `python/flowforge-core/src/flowforge/dsl/workflow_def.py` and `python/flowforge-core/src/flowforge/dsl/schema/workflow_def.schema.json` together (G-10). Then run the sync test.

Tests:
- `python/flowforge-core/tests/unit/test_dsl_schema_sync.py` passes (existing test, run as is).
- New `python/flowforge-core/tests/unit/test_dsl_m0_fields.py`:
  1. `new_fields_default_to_current_behaviour`: a def without the new fields loads and fires unchanged.
  2. `escalation_action_kind_is_closed`: `EscalationAction(kind="raise_priority")` raises `ValidationError`.
  3. `ai_call_is_rejected_until_m7`: a def with an `ai_call` effect raises `NotImplementedError` at fire time, not at load time.

Verification: `cd python/flowforge-core && uv run pytest tests/unit -q` passes. Then `bash scripts/ci/ratchets/check.sh` passes.

### U0-7. Summary plan update

Edit `docs/plans/sota-parity-plan.md`: add a line under the title, "Binding specs: see `docs/plans/sota-parity/README.md`. This summary is superseded where they differ." Replace the seven-item "Decisions I made" list with a link to `decisions.md`.

## Acceptance criteria

- The corrections log exists and every changed row has an entry.
- No em dashes or en dashes in the changed files. Check with `grep -nP '\x{2014}|\x{2013}' docs/sota-research.md`, which must print nothing.
- `dsl_adapter_idempotent` passes on every fixture.
- The schema sync test passes with the new fields.
- docs-qa has zero errors on `docs/plans` and `docs/research/sota-parity*`.
- Ratchets pass.

## Commits (in order)

1. `docs: correct SOTA matrix rows and strength labels`
2. `docs(research): archive vendor sources for SOTA claims`
3. `docs(research): scheduling, tasks, and AI research notes`
4. `build(core): add croniter for schedule parsing`
5. `feat(designer): DSL adapter with idempotent round trip`
6. `feat(core): DSL fields for M1 to M7 with no behaviour change`
7. `docs(plans): point summary plan at binding specs`

Commit messages carry no AI attribution (G-15).
