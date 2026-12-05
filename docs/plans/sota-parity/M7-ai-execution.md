# M7: AI execution

Status: not started. Depends on: M0, M2 (review gate uses human tasks), M6 (`AiPort`, provider code, kill switch). Blocks: nothing in this plan.

Decision IDs (AX-xx) are in `decisions.md`.

## Goal

A workflow state can call a model as an effect. The call is recorded before it runs, the instance waits, and the result comes back as an event. A recorded result replays identically, so simulation and audit reproduce the same run. Cost, model, and data are governed per tenant, and any call can be refused.

## Design in one paragraph

Entering a state with an `ai_call` effect is an ordinary Phase 2 commit. It writes an outbox envelope `wf.ai.call` and stores the `call_id` in the instance context. The worker calls the model outside the engine, writes an `ai_calls` row, and fires `ai_result` or `ai_failed` on the instance with an idempotency key built from `call_id`. The engine never makes a network call (G-02, G-03). Replay reads the recorded output from `ai_calls`, so the same input gives the same run.

## Existing code (verified)

| Symbol | File | Note |
|---|---|---|
| `EffectKind` literal (members include `http_call`, `hibernate`, `start_subworkflow`, `fork_items`) | `python/flowforge-core/src/flowforge/dsl/workflow_def.py` lines 76 to 90 | gains `ai_call` in M0 U0-6 (name only) |
| `Effect` model | same file, line 124 | gains `ai: AiCallSpec | None` |
| `RetryPolicy` | same file, line 115 | reused for worker retries |
| `replay` package | `python/flowforge-core/src/flowforge/replay/` (`simulator.py`, `reconstruct.py`, `fault.py`) | replay of recorded results (AX-07) |
| `engine/replay.py` | `python/flowforge-core/src/flowforge/engine/replay.py` | existing replay entry point |
| `simulation.ts` | `js/flowforge-designer/src/simulation.ts` | simulator in the designer (AX-07) |
| `DrainWorker` | `python/flowforge-outbox-pg/src/flowforge_outbox_pg/worker.py` | the envelope worker |
| `OutboxStatus` (`pending`, `in_flight`, `dispatched`, `dead`) | same file, line 131 | worker states |
| `SettingsPort` | `python/flowforge-core/src/flowforge/ports/settings.py` | budget, allow-list, redaction, pricing |
| `MetricsPort` | `python/flowforge-core/src/flowforge/ports/metrics.py` | AX-11 |
| `AiPort`, `AiRequest`, `AiResult`, `AiTransientError`, `AiPermanentError` | `python/flowforge-core/src/flowforge/ports/ai.py` (M6 U6-1) | the call |
| Human task creation `wf.human_task.create` | M2 U2-4 | review gate (AX-06) |

## Work units

### U7-1. DSL: the `ai_call` effect

File `python/flowforge-core/src/flowforge/dsl/workflow_def.py`. Add (AX-01):

```python
class AiCallSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = None
    prompt_template: str
    inputs: dict[str, str]                 # name -> context dot-path, must start with "context."
    output_schema: dict[str, Any]
    max_tokens: int = PField(default=1024, ge=1, le=8192)
    max_cost_usd: float = PField(default=0.50, gt=0, le=50)
    timeout_seconds: int = PField(default=60, ge=1, le=300)
    retries: int = PField(default=2, ge=0, le=3)
    review: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self: ...
```

`_check` rules, each with its message:
- Every `{{name}}` placeholder in `prompt_template` is a key of `inputs`. Message: `placeholder {{x}} has no input`.
- Every input value starts with `context.` and matches `^context(\.[A-Za-z_][A-Za-z0-9_]*)+$`. Message: `invalid input path: <value>`.
- `output_schema` is a valid JSON Schema: `jsonschema.Draft202012Validator.check_schema(output_schema)`. Add `jsonschema` as a dependency of `flowforge-core` (record the research note in U7-0 below). Message: `output_schema is not valid JSON Schema`.

`Effect` gains `ai: AiCallSpec | None = None`. A validator on `Effect`: `kind == "ai_call"` requires `ai` set; other kinds forbid it.

Schema file: update `workflow_def.schema.json` by hand (G-10). Run the sync test.

Tests `python/flowforge-core/tests/unit/test_dsl_ai_call.py`:

| name | input | expected |
|---|---|---|
| `valid_spec` | one placeholder, matching input, object schema | loads |
| `missing_input` | placeholder `{{doc}}`, no input `doc` | ValidationError `placeholder {{doc}} has no input` |
| `bad_input_path` | input `"doc.text"` | ValidationError `invalid input path` |
| `bad_schema` | `{"type": 5}` | ValidationError `output_schema is not valid JSON Schema` |
| `cost_cap_bounds` | `max_cost_usd = 0` | ValidationError |
| `ai_on_wrong_kind` | `kind="set"` with `ai` set | ValidationError |
| `review_bad_type` | `review: true` with output property `{"type": "array"}` | ValidationError `review requires string, number, boolean, enum, or date fields` |

Commit: `feat(core): ai_call effect spec with validation`

### U7-0. Research note

Before adding `jsonschema` and any model-pricing source, write `docs/research/sota-parity-ai-execution/README.md` with:
- Sources: the Anthropic Messages API reference and the OpenAI-compatible chat reference, both archived under `sources/` with entries in `sources/INDEX.md` (project rule).
- Decision: `jsonschema` (Draft 2020-12) for output validation. Reason: already the standard, and `check_schema` gives the validity check.
- Rejected: a vendor SDK per provider (more code, more dependency churn); storing prompts encrypted in the application (AX-10).

Commit: `docs(research): AI execution sources and decisions`

### U7-2. Recording table and migration

Revision `r7_ai_calls.py` (check the next free number). Table `ai_calls` (AX-04):

| column | type | constraint |
|---|---|---|
| `id` | String(36) | primary key (`call_id`, UUID7) |
| `tenant_id` | String(64) | not null |
| `instance_id` | String(36) | not null |
| `seq` | Integer | not null |
| `state` | String(128) | not null |
| `model` | String(128) | not null |
| `status` | String(16) | not null, CHECK in (`succeeded`, `failed`, `refused`) |
| `reason` | String(64) | null |
| `prompt_sha256` | String(64) | not null |
| `rendered_prompt` | Text | null (redacted, AX-09) |
| `output` | JsonB | null |
| `input_tokens` | Integer | null |
| `output_tokens` | Integer | null |
| `cost_usd` | Numeric(12,6) | not null default 0 |
| `attempts` | Integer | not null default 0 |
| `created_at` | timestamptz | not null |
| `completed_at` | timestamptz | null |

Unique `(instance_id, state, seq)`. Index `ix_ai_calls_budget` on `(tenant_id, created_at)`.

Test: round trip, and `status` CHECK rejects `"pending"`.

Commit: `feat(sqlalchemy): ai_calls table`

### U7-3. Engine: emit the call

In `fire.py`, when a transition enters a state whose effects include `ai_call`:
1. `call_id = new_id()` (uuid6, G-06). The engine is I/O-free but id generation is pure. Record that choice in the research note.
2. Store `instance.context["__ai__"][state_name] = {"call_id": call_id, "status": "pending"}`.
3. Compute `rendered_inputs_sha256` as SHA-256 of the canonical JSON of the input values (sorted keys). This is not the prompt; it lets replay check the inputs match.
4. Emit `OutboxEnvelope(kind="wf.ai.call", body={call_id, tenant_id, instance_id, seq, state, spec: spec.model_dump(), rendered_inputs_sha256}, dedupe_key=f"ai:{instance.id}:{instance.seq}:{state}")`.

Note: the engine does not render the prompt. The worker renders it, so template logic and redaction (AX-09) live in one place.

The state's outgoing transitions are `ai_result` and `ai_failed` (AX-02). If the state is a review state (`review: true`), the decision events are also outgoing. The validator in U7-1 does not check this; the lint rule `no_error_path` (M6 U6-5) covers the missing `ai_failed` path.

Tests `python/flowforge-core/tests/unit/test_fire_ai_call.py`:
1. `entering_emits_call`: envelope kind, body keys, `dedupe_key`.
2. `call_id_stored_in_context`.
3. `leaving_without_result_is_allowed_only_by_declared_events`: firing an event that is not `ai_result` or `ai_failed` while waiting is blocked (`FireBlocked`).

Commit: `feat(core): ai_call effect emits wf.ai.call and waits`

### U7-4. Worker

Package `python/flowforge-ai`, file `src/flowforge_ai/worker.py`. Handler `handle_ai_call(envelope, *, ai: AiPort, settings: SettingsPort, metrics: MetricsPort, db, instances, now)`. Steps (AX-03), in order. Each refusal writes an `ai_calls` row with `status = refused`, fires `ai_failed` with the reason, and returns.

1. If `settings.get(tenant_key(tenant_id, "ai.enabled"))` is false: refuse, `reason = "disabled"`.
2. If `spec.model or FLOWFORGE_AI_MODEL` is not in `settings.get(tenant_key(tenant_id, "ai.model_allow_list"))`: refuse, `reason = "model_not_allowed"`.
3. Render the prompt. For each input, read the context value at its path. If the field has `pii: true` in the form spec, or its path is in `settings.get(tenant_key(tenant_id, "ai.redact_paths"))`, substitute `"[redacted]"` (AX-09). Substitute into `prompt_template` by `{{name}}`. Compute `prompt_sha256`.
4. Estimate cost. `input_tokens_estimate = ceil(len(rendered) / 4)`, output estimate `max_tokens`. Price from `settings.get(tenant_key(tenant_id, "ai.pricing"))[model]` with keys `input_per_mtok` and `output_per_mtok` (USD). A model with no price: refuse, `reason = "unpriced_model"`. If the estimate exceeds `spec.max_cost_usd`: refuse, `reason = "cost_cap"`.
5. Budget: `spent = SUM(cost_usd)` from `ai_calls` for the tenant in the current UTC month. If `spent + estimate > settings.get(tenant_key(tenant_id, "ai.budget_usd_month"))`, refuse, `reason = "budget"`. A budget of 0 refuses every call (AX-08).
6. Call `ai.complete(AiRequest(model, system, prompt, max_tokens, timeout_seconds))`. On `AiTransientError`, retry up to `spec.retries` with delay `min(30, 2 ** attempt)` seconds. On `AiPermanentError`, fail with `reason = "provider_error"` (no retry).
7. Parse `result.text` with `json.loads`. Validate with `jsonschema.Draft202012Validator(spec.output_schema).validate`. A failure is final: `reason = "schema_mismatch"`, no retry.
8. Record the row with `status = succeeded`, tokens, and the actual `cost_usd` from `ai.pricing`.
9. If `spec.review`: emit `wf.human_task.create` (M2) with `form_values = output` and `allowed_events` from the state's outgoing transitions; do not fire `ai_result` yet (AX-06). The review decision then fires the event.
   Otherwise fire `ai_result` with payload `{call_id, output}` and `idempotency_key = f"ai:{call_id}:result"`.
10. Any refusal or final failure fires `ai_failed` with `{call_id, reason}` and `idempotency_key = f"ai:{call_id}:failed"`.

The worker writes the `ai_calls` row and fires the event in one transaction, so a crash cannot record a call without its event (G-03 applies to the event side).

Metrics (AX-11), through `MetricsPort.emit(name, value, labels)` for counters and `record_histogram` for latency: `flowforge_ai_calls_total{status,reason}`, `flowforge_ai_tokens_total{direction}`, `flowforge_ai_cost_usd_total`, `flowforge_ai_latency_seconds` (histogram).

Tests `python/flowforge-ai/tests/test_ai_worker.py`. The model is the only fake, and it is served by `pytest-httpserver` (G-11):

| name | setup | expected |
|---|---|---|
| `disabled_refuses` | `ai.enabled` false | `ai_calls.status == refused`, `reason == disabled`, no provider request |
| `allow_list_refuses` | model not listed | `model_not_allowed` |
| `redaction_applied` | input path listed in `ai.redact_paths` | rendered prompt holds `[redacted]`, and the stored `rendered_prompt` too |
| `cost_cap_refuses_before_call` | huge input | `cost_cap`, zero provider requests |
| `budget_refuses` | budget 0.0001, one prior call | `budget` |
| `transient_retry_then_ok` | server 500 then 200 | `attempts == 2`, `succeeded` |
| `schema_mismatch_no_retry` | 200 with text not matching schema | `schema_mismatch`, one provider request |
| `success_fires_result` | 200 valid | `ai_result` event on the instance with `call_id` |
| `review_creates_task` | `review: true`, 200 valid | one `wf.human_task.create`, no `ai_result` yet |
| `duplicate_envelope_one_call` | handler run twice on one envelope | one `ai_calls` row, one provider request |

Canary: remove the budget check in a scratch copy; `budget_refuses` fails. Record it.

Commit per group: `feat(ai): worker with refusal ladder and cost guard`, then `feat(ai): result events, review gate, and metrics`.

### U7-5. Replay from recorded results

Replay (AX-07) uses the recorded output. Both runtimes implement the same rule, and one shared fixture decides it.

Python: `python/flowforge-core/src/flowforge/replay/simulator.py` accepts `recorded_ai: Mapping[str, Mapping[str, Any]]` keyed by `state` name (or `call_id`). When a state with an `ai_call` is reached:
- recording present: produce `ai_result` with the recorded `output`, without calling a provider;
- recording missing: produce `ai_failed` with `reason = "no_recording"`.

TypeScript: `js/flowforge-designer/src/simulation.ts` gets the same parameter and the same rule.

Shared fixture `tests/cross_runtime/fixtures/ai_replay_cases.json`: an array of `{definition, recorded_ai, events, expected_final_state, expected_events}`. Both the Python test and the vitest test read it.

Tests:
- `python/flowforge-core/tests/unit/test_replay_ai.py`: reads the fixture, asserts each case.
- `js/flowforge-designer/__tests__/simulation-ai.test.ts`: reads the same fixture and asserts each case.
- Byte-identical replay: replaying a recorded run twice produces identical trace JSON (`json.dumps(sort_keys=True)` equality).

Commit: `feat(core,designer): replay uses recorded AI outputs with one shared fixture`

### U7-6. Review gate end to end

Test `python/flowforge-ai/tests/test_review_gate.py` (real Postgres, M2 tables):
- Worker produces a review task; a reviewer completes it with `decision="approve"` and `values`; the instance moves to the state's `approve` target.
- The decision values must validate against a form spec built from the output schema. Map each output property to a `FieldKind`: `string` to `text`, `number` to `number`, `boolean` to `boolean`, `string` with `enum` to `enum` (options from the enum array), `string` with `format: date` to `date`. Any other type makes the `ai_call` spec invalid at load time, with the message `review requires string, number, boolean, enum, or date fields`. This rule is part of U7-1's validator and is tested there, in the table row `review_bad_type`. The mapping is documented in `docs/ai-execution.md`.

Commit: `test(ai): review gate end to end`

### U7-7. Governance settings and kill switch

Settings keys (AX-08, AX-12, AX-09):
- `ai.enabled` (per tenant, default false).
- `ai.budget_usd_month` (default 0).
- `ai.pricing` (no default; a model without a price is refused).
- `ai.model_allow_list` (default `["claude-sonnet-5-5"]`).
- `ai.redact_paths` (default `[]`).

Setting `ai.enabled` false refuses queued calls at step 1 of the worker. The worker reads settings per call (no cache), so the kill switch is immediate.

Test: `kill_switch_refuses_queued_call`: enqueue a call, set `ai.enabled = false`, run the worker. Refused with `disabled`, zero provider requests.

Commit: `feat(ai): governance settings and kill switch test`

### U7-8. Designer surface

In the modeller (M4) and the AI panel (M6):
- An `ai_call` effect editor: model select (from the allow list), prompt template with placeholder completion, inputs as path rows, the output JSON Schema in a text area with a parse check, the cost cap, timeout, retries, and the review toggle.
- Validation mirrors U7-1 in TypeScript, with the same messages.
- The simulator (U7-5) shows the recorded output or the `no_recording` failure in the trace.

Tests: `js/flowforge-designer/__tests__/aiEffectEditor.test.tsx`: the same messages as the Python validator for each case in the U7-1 table.

Commit: `feat(designer): ai_call effect editor with mirrored validation`

## Flag

`ai.enabled` (per tenant, default false). Off means the worker refuses with `disabled` and the editor hides the effect kind.

## Acceptance criteria

- Every named test passes. The canary `budget_refuses` is shown to fail when the check is removed.
- Replay is byte-identical for every case in `ai_replay_cases.json` in both runtimes.
- A call is never made without an `ai_calls` row written first in the same transaction as the attempt record. Test: `row_before_call` (the row exists when the provider mock receives the request; use the request hook of `pytest-httpserver`).
- No secret appears in logs or the audit payload. Test: `no_key_in_logs` (capture logs during a call with a known key value and assert the key string is absent).
- Ratchets pass. `make audit-2026-conformance-p0` passes. `scripts/check_all.sh` passes.
- docs-qa clean. `docs/ai-execution.md` written: the effect, the refusal ladder with each reason, the review mapping, replay rules, and the settings table.

## Commit order

1. `docs(research): AI execution sources and decisions` (U7-0)
2. `feat(core): ai_call effect spec with validation` (U7-1)
3. `feat(sqlalchemy): ai_calls table` (U7-2)
4. `feat(core): ai_call effect emits wf.ai.call and waits` (U7-3)
5. `feat(ai): worker with refusal ladder and cost guard` (U7-4a)
6. `feat(ai): result events, review gate, and metrics` (U7-4b)
7. `feat(core,designer): replay uses recorded AI outputs with one shared fixture` (U7-5)
8. `test(ai): review gate end to end` (U7-6)
9. `feat(ai): governance settings and kill switch test` (U7-7)
10. `feat(designer): ai_call effect editor with mirrored validation` (U7-8)
11. `docs(ai): execution reference`

Push after each commit. No AI attribution lines.

## Not in scope

- Agentic steps (AX-13).
- Streaming responses. The result is a single JSON object.
- Tool calls by the model.
- Application-level encryption of prompts and outputs (AX-10). Protection is the database's own encryption at rest.
