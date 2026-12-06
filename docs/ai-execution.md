# AI execution

An `ai_call` effect lets a workflow call a model, wait for the result, and
optionally require human review. The model call is governed by settings read
at call time; every refusal is recorded and surfaced as `ai_failed`.

## The effect

| Field | Default | Rule |
| --- | --- | --- |
| `model` | none | Must be in `ai.model_allow_list` |
| `prompt_template` | required | `{{name}}` placeholders must have matching inputs |
| `inputs` | `{}` | Values are context dot-paths beginning with `context.` |
| `output_schema` | `{}` | Valid JSON Schema (Draft 2020-12) |
| `max_tokens` | 1024 | 1 to 8192 |
| `max_cost_usd` | 0.50 | Greater than 0, at most 50 |
| `timeout_seconds` | 60 | 1 to 300 |
| `retries` | 2 | 0 to 3 |
| `review` | false | When true, output fields must map to reviewable types |

Entering an `ai_call` state emits `wf.ai.call` with a `call_id` and stores the
id in the instance context. While the call is outstanding, only `ai_result`
and `ai_failed` may advance the instance.

## Refusal ladder

The worker evaluates these in order and stops at the first failure. Each
refusal writes an `ai_calls` row with `status = refused` and fires
`ai_failed` with the reason.

| Reason | Cause |
| --- | --- |
| `disabled` | `ai.enabled` false for the tenant |
| `model_not_allowed` | Model absent from `ai.model_allow_list` |
| `unpriced_model` | No pricing entry for the model |
| `cost_cap` | Estimated cost exceeds `max_cost_usd` |
| `budget` | Monthly spend would exceed `ai.budget_usd_month` |
| `provider_error` | Transport or HTTP error after retries |
| `schema_mismatch` | Provider output is not valid JSON |

Call rows and result events are written in one transaction. A failure while
writing the event leaves neither the call row nor the event behind.

## Review gate

With `review: true`, the worker emits `wf.human_task.create` instead of
`wf.ai.result` and returns `awaiting_review`. The host resolves candidates
through RBAC and creates the task. A reviewer claims it, supplies values
validated against the form spec built from the output schema, and completes
it with `approve`; the instance then takes its `approve` transition. A
`reject` decision takes the failure path.

| Output schema type | Form field kind |
| --- | --- |
| `string` | `text` |
| `number` | `number` |
| `boolean` | `boolean` |
| `string` with `enum` | `enum`, options from the enum array |
| `string` with `format: date` | `date` |

Any other type is rejected at load time with
`review requires string, number, boolean, enum, or date fields`. The
`review_bad_type` case in `test_dsl_ai_call.py` is the canary: the JSON Schema
itself is valid, so the rule is load-bearing.

## Replay

Recorded AI outputs are replayed byte-identically in Python and TypeScript
from `tests/cross_runtime/fixtures/ai_replay_cases.json`. Replay never calls
a provider and uses the stored output or the `no_recording` failure.

## Settings

| Key | Default |
| --- | --- |
| `ai.enabled` | false |
| `ai.budget_usd_month` | 0 |
| `ai.pricing` | no default; unpriced models are refused |
| `ai.model_allow_list` | `["claude-sonnet-5-5"]` |
| `ai.redact_paths` | `[]` |

Settings are read on every call, so the kill switch takes effect on the next
request. No API key or secret is written to logs or audit payloads.
