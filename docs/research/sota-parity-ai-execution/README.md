# Research: AI execution sources and decisions (M7 U7-0)

## Sources

- Anthropic Messages API reference, archived under `sources/` with an entry in
  `docs/research/sota-parity/sources/INDEX.md`.
- OpenAI-compatible chat completions reference, archived with the same index.
- JSON Schema Draft 2020-12 specification and the `jsonschema` validation
  library documentation.

## Decision: `jsonschema` Draft 2020-12

Output validation uses `jsonschema.Draft202012Validator.check_schema` for
schema validity and instance validation for provider results. It is the
established standard and needs no vendor-specific schema dialect.

## Rejected alternatives

- A vendor SDK per provider: more code and dependency churn for two call
  shapes that fit a single `AiPort`.
- Storing prompts encrypted in the application: keys would live beside the
  data they protect. Versioned prompt templates plus a prompt hash give the
  provenance needed without that exposure.

## Consequence

The core remains I/O-free: providers are wired as `AiPort` adapters by the
host. The worker reads governance settings at call time, records refusals,
and writes the call row together with its result or review event.
