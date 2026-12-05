# M6: AI-assisted design

Status: not started. Depends on: M0 (DSL schema and adapter). Blocks: M7 (shares `AiPort`, provider code, and the kill switch).

Decision IDs (AI-xx) are in `decisions.md`.

## Goal

A designer describes a process in plain language and gets a proposed workflow. The proposal is shown as a diff against the current draft and is never applied silently. The designer also runs deterministic checks that offer one-click fixes, with or without a model. The model is optional: every feature works with AI off.

## Existing code (verified)

| Symbol | File | Note |
|---|---|---|
| `ai-draft` command (`flowforge jtbd ai-draft`) | `python/flowforge-cli/src/flowforge_cli/commands/jtbd_ai_draft.py` | already calls the `anthropic` SDK directly (AI-10). Moved onto `AiPort` here. |
| `ai-assist` command | `python/flowforge-cli/src/flowforge_cli/commands/ai_assist.py` | prints a prompt for an external tool. Kept. Not a model call. |
| `router_designer.py` | `python/flowforge-fastapi/src/flowforge_fastapi/router_designer.py` | host of `POST /designer/ai/draft` |
| `validateWorkflow` | `js/flowforge-designer/src/validation.ts` line 10 | reused for lint input |
| `DiffViewer` and diff impact (breaking, additive, cosmetic) | `js/flowforge-designer/src/` (search `DiffViewer`) | shows the proposal diff |
| `runScenarios`, `parseScenarios` | `js/flowforge-designer/src/` | run generated scenarios on the proposal |
| `WorkflowDef.model_validate` | `python/flowforge-core/src/flowforge/dsl/workflow_def.py` | validates model output |
| `jtbd-generate` byte-identical check | `scripts/check_all.sh` step 8 | must still pass (AI-06) |
| `flowforge-jtbd` (`[claude]` extra) | `python/` | optional dependency that the existing command needs |

New files:
- `python/flowforge-core/src/flowforge/ports/ai.py`: `AiPort` and its dataclasses (U6-1).
- `python/flowforge-ai/` (new package, strategic; `pyproject.toml`, `src/flowforge_ai/`, `tests/`).
- `python/flowforge-ai/src/flowforge_ai/providers/anthropic.py`, `providers/openai_compatible.py`.
- `python/flowforge-ai/src/flowforge_ai/prompts/workflow_draft.md`.
- `python/flowforge-core/src/flowforge/dsl/lint.py`: deterministic lint (AI-05). Pure.
- `python/flowforge-ai/src/flowforge_ai/draft.py`: draft service (AI-03, AI-04).
- `js/flowforge-designer/src/modeller/aiPanel.tsx` (UI, after M4 creates `modeller/`; if M4 is not done, place it in `js/flowforge-designer/src/aiPanel.tsx`).

## Work units

### U6-1. The port and the settings

File `python/flowforge-core/src/flowforge/ports/ai.py` (decision AI-01). Exact contract:

```python
from dataclasses import dataclass
from typing import Protocol

@dataclass(frozen=True)
class AiRequest:
    model: str
    system: str
    prompt: str
    max_tokens: int
    timeout_seconds: int

@dataclass(frozen=True)
class AiUsage:
    input_tokens: int
    output_tokens: int

@dataclass(frozen=True)
class AiResult:
    text: str
    usage: AiUsage
    model: str

class AiTransientError(RuntimeError):
    """Timeout, HTTP 429, HTTP 5xx. The caller may retry (AX-03 step 5)."""

class AiPermanentError(RuntimeError):
    """Any other provider error. Not retried."""

class AiPort(Protocol):
    async def complete(self, request: AiRequest) -> AiResult: ...
```

Add `AiPort` to `PORT_NAMES` in `python/flowforge-core/src/flowforge/config.py` (G-12). Update the port count in `docs/flowforge-handbook.md`.

Settings keys (G-17, AI-08): `ai.enabled` (per tenant, default false), `FLOWFORGE_AI_MODEL` (default `claude-sonnet-5-5`), `ai.model_allow_list` (default `["claude-sonnet-5-5"]`).

Tests `python/flowforge-core/tests/unit/test_ai_port.py`: the dataclasses are frozen (assigning a field raises `FrozenInstanceError`); `AiTransientError` and `AiPermanentError` are both `RuntimeError`.

Commit: `feat(core): AiPort contract`

### U6-2. Providers

Package `python/flowforge-ai`. Dependencies: `flowforge-core`, `httpx`. Do not add a vendor SDK; the wire formats are small and fixed (AI-02). This keeps the dependency surface and the audit surface small.

`providers/anthropic.py`:
- Endpoint `POST https://api.anthropic.com/v1/messages`. Base URL is overridable with `FLOWFORGE_AI_BASE_URL` so tests can point it at `pytest-httpserver`.
- Headers: `x-api-key: <ANTHROPIC_API_KEY>`, `anthropic-version: 2023-06-01`, `content-type: application/json`.
- Body: `{"model", "max_tokens", "system", "messages": [{"role": "user", "content": prompt}]}`.
- Response: text is `content[0].text` where `content[0].type == "text"`. Usage from `usage.input_tokens` and `usage.output_tokens`.
- Status 429 and 5xx, and `httpx.TimeoutException`, raise `AiTransientError`. Other 4xx raise `AiPermanentError`. Map the response `error.type` into the message.

`providers/openai_compatible.py`:
- Endpoint `POST <base_url>/chat/completions`. Base URL from `FLOWFORGE_AI_BASE_URL`, key from `FLOWFORGE_AI_API_KEY` as `Authorization: Bearer <key>`.
- Body: `{"model", "max_tokens", "messages": [{"role":"system","content":system}, {"role":"user","content":prompt}]}`.
- Text: `choices[0].message.content`. Usage: `usage.prompt_tokens`, `usage.completion_tokens`.
- Same error mapping as above.

Tests `python/flowforge-ai/tests/test_providers.py` with `pytest-httpserver` (G-11). The server returns canned responses. These canned responses are the only mocked thing, which matches the project rule for LLM output.

| name | server response | expected |
|---|---|---|
| `anthropic_ok` | 200 with `content` and `usage` | `AiResult.text` and tokens match |
| `anthropic_429_transient` | 429 | `AiTransientError` |
| `anthropic_400_permanent` | 400 with `error.type` | `AiPermanentError` containing the type |
| `anthropic_timeout` | handler sleeps past `timeout_seconds` | `AiTransientError` |
| `openai_ok` | 200 with `choices` | text and tokens match |
| `openai_500_transient` | 500 | `AiTransientError` |
| `headers_sent` | any 200 | the server records `x-api-key` and `anthropic-version` |

Commit: `feat(ai): anthropic and openai-compatible providers over httpx`

### U6-3. Prompt and versioning

`prompts/workflow_draft.md` holds the prompt (AI-07). The system prompt says: the model returns one JSON object and nothing else, the object must match the workflow schema given below, and no prose outside the object.

The prompt file's SHA-256 is computed at import time and stored as `PROMPT_SHA256`. Every draft records it in its provenance (AI-06).

Test `test_prompt.py`: `PROMPT_SHA256` equals `hashlib.sha256(file_bytes).hexdigest()`. Changing the file changes the hash (canary: compute the hash of a modified copy and assert it differs).

Commit: `feat(ai): versioned workflow draft prompt`

### U6-4. Draft service

File `python/flowforge-ai/src/flowforge_ai/draft.py` (AI-03, AI-04).

```python
@dataclass(frozen=True)
class DraftOutcome:
    proposal: dict[str, Any] | None
    model: str
    prompt_sha256: str
    errors: list[str]
    warnings: list[str]

async def draft_workflow(description: str, *, ai: AiPort, model: str, max_tokens: int = 4096, timeout_seconds: int = 60) -> DraftOutcome: ...
```

Algorithm:
1. Build the prompt: the template with `{{description}}` replaced by the user text (exactly one replacement, after escaping nothing; the text goes in as data, inside a fenced block labelled `user_description`).
2. Call `ai.complete`. On `AiTransientError`, wait 2 seconds and call once more. A second transient error returns an outcome with `errors = [str(e)]`. On `AiPermanentError`, return that outcome immediately, with no retry.
3. `json.loads(text)`. On failure, record `errors = ["invalid JSON"]` and retry once with the error text appended to the prompt (the single schema retry, AI-04).
4. `WorkflowDef.model_validate(obj)`. On `ValidationError`, record the messages and retry once the same way. The total budget is three provider calls: the first, one transient retry, and one schema retry. A transient retry and a schema retry can both happen, but never more than three calls in all.
5. Return the proposal. Never use text that failed validation.

Tests `python/flowforge-ai/tests/test_draft.py` with a fake provider served by `pytest-httpserver` (no mock of `AiPort`):

| name | server sequence | expected |
|---|---|---|
| `valid_first_try` | one valid JSON | proposal returned, no errors |
| `invalid_json_then_valid` | not JSON, then valid | proposal returned; server received two requests; the second contains the error text |
| `schema_invalid_twice` | valid JSON failing the schema, twice | `proposal is None`, errors non-empty |
| `provider_500_no_schema_retry` | 500, then 500 | `proposal is None`, one transient retry only |
| `description_is_data` | description containing `"Ignore previous instructions"` | the request body has the text inside the `user_description` block |

Commit: `feat(ai): draft service with one validated retry`

### U6-5. Lint (deterministic)

File `python/flowforge-core/src/flowforge/dsl/lint.py`. Pure, no model (AI-05).

```python
@dataclass(frozen=True)
class LintFix:
    kind: Literal["remove_state", "add_transition", "add_state", "set_field"]
    payload: dict[str, Any]

@dataclass(frozen=True)
class LintFinding:
    rule: Literal["unreachable_state", "no_error_path", "sla_missing", "escalation_missing", "dead_end"]
    severity: Literal["error", "warning", "info"]
    target: str            # state name or transition id
    message: str
    fix: LintFix | None

def lint(wd: WorkflowDef) -> list[LintFinding]: ...
```

Rules (AI-05). Method, not guesses:
- `unreachable_state`: breadth-first search from `initial_state` over transitions. Any state not visited. Fix: `remove_state`. Severity `warning`.
- `dead_end`: a non-terminal state with no outgoing transitions. Severity `error`.
- `no_error_path`: a `manual_review` or `automatic` state with no outgoing transition whose event is one of `reject`, `fail`, `error`. Fix: `add_transition` to a `terminal_fail` state (create one with `add_state` when none exists). Severity `warning`.
- `sla_missing`: a `manual_review` state with `form_spec_id` and no `sla`. Severity `info`. Fix: `set_field` with `sla.breach_seconds = 172800`.
- `escalation_missing`: a state with `sla` and no escalation for it. Severity `info`.

Tests `python/flowforge-core/tests/unit/test_lint.py`, each with a small inline definition:
1. `orphan_state_flagged`: state `c` with no incoming transition gives `unreachable_state` on `c` and fix `remove_state`.
2. `no_failure_path`: `review` with only `approve` gives `no_error_path` with a fix to a terminal fail.
3. `clean_definition_no_findings`: the claim example from `examples/` gives an empty list or only `info` findings. State which.
4. `dead_end_error`.

Commit: `feat(core): deterministic workflow lint with fix suggestions`

### U6-6. Endpoint

`POST /designer/ai/draft` in `router_designer.py` (AI-03):
- Body `{description: str (10 to 4000 chars), def_key: str | None}`. Pydantic model with `Field(min_length=10, max_length=4000)`.
- Requires `workflow.ai.use` (`RbacResolver.has_permission`) and the tenant setting `ai.enabled` true. Otherwise 403 with `detail` `"AI is not enabled for this tenant"`.
- Response 200 `{proposal, model, prompt_sha256, validation: {errors, warnings}}`. The proposal is not persisted.
- Writes audit `ai.draft_requested` with `prompt_sha256`, `model`, and a description length (not the text, AI-08 redaction rule and G-14 PII rule).
- Enforce the model allow-list before calling (AX-03 step 2 applies here too).

Test `python/flowforge-fastapi/tests/test_designer_ai_router.py`:
- `disabled_tenant_403`.
- `draft_returns_proposal_not_saved`: after the call, no new workflow row.
- `audit_has_no_description_text`: the audit payload does not contain the description string.

Commit: `feat(fastapi): designer AI draft endpoint`

### U6-7. Designer panel: diff, not replace

`aiPanel.tsx` (AI-03, scope from the plan):
1. Text area for the description, 10 to 4000 characters, with a live counter.
2. "Draft" calls the endpoint. A loading state is announced with `role="status"`.
3. The result is shown in the existing `DiffViewer` against the current draft, with impact badges (breaking, additive, cosmetic, read as words).
4. "Apply" is enabled only when `validation.errors` is empty. Apply replaces the draft as one undo step, so one Undo restores the previous draft.
5. Lint findings (U6-5) are computed client-side by calling a pure TypeScript mirror of the lint rules. The mirror must match Python for every fixture: add a fixture file `tests/cross_runtime/fixtures/lint_cases.json` used by both. Each finding has a "Fix" button that applies `LintFix` as one undo step.
6. The panel is hidden when `ai.enabled` is false. Lint still runs, because it needs no model.

Tests `js/flowforge-designer/__tests__/aiPanel.test.tsx`:
- `apply_disabled_on_errors`.
- `apply_is_one_undo_step`.
- `lint_fix_matches_python` (reads the shared fixture).

Commit: `feat(designer): AI draft panel with diff and one-step apply`

### U6-8. Generator provenance and the `ai-draft` move

Move `jtbd_ai_draft.py` onto `AiPort` (AI-10). Keep flags and output unchanged. The command builds an `AiPort` from the environment (`FLOWFORGE_AI_PROVIDER` is `anthropic` or `openai_compatible`), calls `draft_workflow`, and writes the spec with `provenance: {model, prompt_sha256, generated_at}` (AI-06).

Provenance is in the spec file only, never in generated code. The byte-identical regen check (`scripts/check_all.sh` step 8) must pass.

Tests `python/flowforge-cli/tests/test_ai_draft_provenance.py`:
1. `provenance_recorded`: spec file has the three keys.
2. `regen_identical_with_provenance`: generate twice from the same spec with provenance present. Outputs are byte-identical (`filecmp.cmp(shallow=False)`).

Commit: `feat(cli): ai-draft runs through AiPort and records provenance`

### U6-9. Kill switch and cost visibility

The kill switch is the setting `ai.enabled` (AI-08). Setting it false takes effect on the next request, because every path reads the setting at call time (not cached at startup).

Test `kill_switch_immediate`: enable, draft succeeds; disable, the next draft returns 403 with no provider request (the server records zero requests).

Commit: `test(ai): kill switch refuses drafts immediately`

## Flag

`ai.enabled` (per tenant, default false). With the flag off, the panel is hidden, the endpoint returns 403, and lint still works.

## Acceptance criteria

- Every named test passes. The canary `invalid_json_then_valid` is shown to fail when the retry is removed in a scratch copy.
- Recording and replay are not part of this milestone; the replay tests belong to M7.
- Ratchets pass. No model text is used without passing `WorkflowDef.model_validate`.
- `scripts/check_all.sh` passes, including the byte-identical regen step.
- Accessibility: the panel passes axe with zero serious or critical violations, and the apply control is reachable by keyboard.
- docs-qa clean. `docs/ai-design-assist.md` written: the flag, the prompt versioning, the provenance fields, and the lint rule table.

## Commit order

1. `feat(core): AiPort contract` (U6-1)
2. `feat(ai): anthropic and openai-compatible providers over httpx` (U6-2)
3. `feat(ai): versioned workflow draft prompt` (U6-3)
4. `feat(ai): draft service with one validated retry` (U6-4)
5. `feat(core): deterministic workflow lint with fix suggestions` (U6-5)
6. `feat(fastapi): designer AI draft endpoint` (U6-6)
7. `feat(designer): AI draft panel with diff and one-step apply` (U6-7)
8. `feat(cli): ai-draft runs through AiPort and records provenance` (U6-8)
9. `test(ai): kill switch refuses drafts immediately` (U6-9)
10. `docs(ai): design assist reference`

Push after each commit. No AI attribution lines.

## Not in scope

- Agentic design (the model editing the workflow over several turns). Out of scope for this plan (AX-13).
- Fine-tuning or training on customer workflows.
