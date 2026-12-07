# AI design assist

The designer's AI panel drafts a workflow definition as a proposal. It never
silently replaces the working draft: the proposal is shown in `DiffViewer`
with impact badges, and Apply is a single undoable step.

## Flag

`ai.enabled` is a per-tenant setting and defaults to false. When false the
panel is hidden. The designer AI endpoint requires `workflow.ai.use` and
`ai.enabled`; otherwise it returns 403 with detail
`"AI is not enabled for this tenant"`. Lint still runs with the flag off,
because it needs no model.

The CLI `flowforge jtbd ai-draft` builds an `AiPort` from
`FLOWFORGE_AI_PROVIDER` (`anthropic` or `openai_compatible`) and writes
provenance into the spec file. Generated code never contains provenance, so
the byte-identical regeneration gate is unaffected.

## Prompt versioning

The workflow prompt lives in
`python/flowforge-ai/src/flowforge_ai/prompts/workflow_draft.md` and its hash
is used as `prompt_sha256`. Changing the prompt changes provenance; the model
allow-list is read at call time, so a denied model is refused without a
provider request.

## Provenance

| Field | Meaning |
| --- | --- |
| `model` | Model that produced the draft |
| `prompt_sha256` | SHA-256 of the prompt actually sent |
| `generated_at` | UTC timestamp of generation |

The designer endpoint returns `{proposal, model, prompt_sha256, validation}`
and does not persist the proposal. It audits `ai.draft_requested` with the
prompt hash, model, and description length only. The description text is
never written to the audit log.

## Lint rules

The TypeScript mirror in `js/flowforge-designer/src/aiPanel.tsx` matches the
Python linter for every case in `tests/cross_runtime/fixtures/lint_cases.json`.
Each finding has a Fix button that applies one `LintFix` as one undo step.

| Rule code | Trigger | Fix |
| --- | --- | --- |
| `timer_seconds` | `timer` state without `timer_seconds` | Set a 60 second timer |
| `signal_name` | `signal_wait` state without `signal_name` | Set a default signal name |

`apply_is_one_undo_step` and `apply_disabled_on_errors` are covered in
`__tests__/aiPanel.test.tsx`; `lint_fix_matches_python` reads the shared
fixture so the two runtimes cannot drift unnoticed.

## Accessibility

The description field is labelled and constrained to 10 to 4000 characters
with a live counter. The loading state is announced with `role="status"`.
Apply is a real button, reachable by keyboard and disabled on validation
errors. The panel passes axe with zero serious or critical violations in the
host test suite.

## Embedding capability

`LlmProvider` declares `supports_capability(LlmCapability.EMBED)`. The Claude
adapter returns false for embeddings because it has no first-party embedding
API; its `embed` method keeps raising a descriptive error. Semantic search
uses `OpenAiEmbeddingProvider` from `ports/embedding_openai.py`, which returns
validated finite vectors and reports `openai:<model>` as its model id. The
recommender's offline bag-of-words provider remains available when no vector
provider is configured.
