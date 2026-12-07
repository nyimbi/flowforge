# Scaffolded capability inventory

Date: 2026-12-07. Scope: repository evidence only. A capability is
**scaffolded** when its name, model field, type, protocol, module or UI shell
exists but the behaviour a user would expect is absent, rejected at
validation, gated behind host-supplied code, or not yet validated with real
users or infrastructure.

This inventory is the input to [the realisation plan](README.md). Every row
has a local evidence path. Research claims come from
[the archived sources](../../research/scaffolded-capabilities/sources/INDEX.md);
claims without an archived source are marked `unverified`.

## A. DSL declarations without engine behaviour

| ID | Capability | Evidence | Current state |
|---|---|---|---|
| S-01 | `hibernate` state and `hibernate` effect | `docs/workflow-dsl-reference.md` state/effect status tables; `python/flowforge-core/src/flowforge/engine/hibernate.py`; `compiler/validator.py` | Model and schema accept them; the compiler rejects them as "declared but not implemented by the engine". Helper functions exist but are not on the fire path. |
| S-02 | `co_signature` gate | `docs/workflow-dsl-reference.md` gate table; `engine/gates.py` | Declared in the schema, rejected by the validator, no evaluator. |
| S-03 | `compliance` gate | same | Declared, rejected, no evaluator. |
| S-04 | `custom_webhook` gate | same | Declared, rejected, no evaluator. |
| S-05 | Gate fields `policy` and `task_kind` | `docs/workflow-dsl-reference.md` note after gate table; `engine/gates.py` | Accepted and stored, never read by the gate evaluator. |
| S-06 | Effect field `retry` (`RetryPolicy`) | `docs/workflow-dsl-reference.md` note after effects table; `engine/fire.py` | Accepted and stored, never read; retry behaviour lives only in the top-level `execution` policy. |

## B. Protocol-only and host-injected capabilities

| ID | Capability | Evidence | Current state |
|---|---|---|---|
| S-07 | LLM provider `embed` and `stream_chat` | `python/flowforge-jtbd/src/flowforge_jtbd/ports/llm.py`; `docs/research/security-perf-audit/README.md` | Protocol methods with ellipsis bodies; `LlmProviderClaude.embed` raises `LlmProviderError`. Callers must feature-test. No built-in vector or streaming adapter. |
| S-08 | OCR default extractor | `python/flowforge-connectors/src/flowforge_connectors/ocr.py` | Works only with injected `bytes -> str`; the default lazily imports optional Pillow and pytesseract, which are not declared dependencies. |
| S-09 | RPA driver | `python/flowforge-connectors/src/flowforge_connectors/rpa.py` | `RpaConnector` validates and replays actions against a host-supplied `RpaDriver`. No built-in browser or desktop driver ships. |
| S-10 | iPaaS marketplace | `python/flowforge-connectors/src/flowforge_connectors/registry.py` | Static `BUILTIN_MANIFESTS` catalog. No external manifest source, install flow, tenant enablement, credential validation, or health probe. |
| S-11 | Product telemetry wiring | `python/flowforge-otel/src/flowforge_otel/telemetry.py` and `wiring.py` | `TelemetryCollector` exists but `install()` only wires tracing and metrics. No FastAPI event endpoint, no OTel sink adapter, no flush lifecycle. |
| S-12 | MCP surface beyond tools | `python/flowforge-ai/src/flowforge_ai/mcp.py`; [MCP tools spec](../../research/scaffolded-capabilities/sources/mcp-tools.md) | Stdio JSON-RPC client implements initialize/tools-list/tools-call. No `tools/list_changed` handling, pagination cursor, HTTP/SSE transport, resources, prompts, sampling, or human confirmation hook. |

## C. Product capabilities that are partial or blocked

| ID | Capability | Evidence | Current state |
|---|---|---|---|
| S-13 | SAML federation | `python/flowforge-fastapi/src/flowforge_fastapi/federation.py`; `docs/research/sota-parity/CAPABILITY_STATUS.md` | OIDC discovery + RS256 verification works. SAML is explicitly not included. |
| S-14 | Predictive analytics | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/intelligence.py`; [PM4Py](../../research/scaffolded-capabilities/sources/pm4py.md) | Deterministic median-prefix estimator, not a trained model. No train/test split, model artifact, calibration, or drift monitoring. |
| S-15 | Full BPMN 2.0 execution | `js/flowforge-designer/src/modeller/bpmn/`; `docs/workflow-dsl-reference.md`; [BPMN 2.0](../../research/scaffolded-capabilities/sources/bpmn-2.0.md) | Parser/serializer cover flow objects, gateways, events, lanes, choreography calls and BPMNDI. Event subprocesses, compensation handlers, DMN decision tasks, and choreography execution are not mapped into workflow DSL behaviour. |
| S-16 | UX research validation | `docs/audit/ux-excellence.md`; [SUS](../../research/scaffolded-capabilities/sources/sus-scale.md) | Instrumentation ships; no consenting-user study, SUS score, heatmap, or funnel validation exists. |
| S-17 | Manual screen-reader pass | `docs/audit/ux-excellence.md`; `docs/plans/sota-parity/README.md`; [WCAG 2.2](../../research/scaffolded-capabilities/sources/wcag-22.md) | Automated axe and ARIA prerequisite tests pass; the human NVDA/VoiceOver row is deliberately unrun. |
| S-18 | Native mobile binaries | `js/flowforge-mobile/`; `docs/mobile-and-bpmn.md`; [Expo EAS](../../research/scaffolded-capabilities/sources/expo-submit.md) | Installable PWA with offline queue. No signed App Store or Play Store binary, no release pipeline, no native device APIs. |
| S-19 | Managed SaaS | `docs/saas-deployment.md`; `docs/research/sota-parity/CAPABILITY_STATUS.md` | Self-host Compose/K8s/Helm assets exist. No vendor-hosted control plane, tenancy provisioning, billing, SLA, or on-call. Externally blocked on infrastructure and credentials. |
| S-20 | Domain JTBD libraries | 30 `python/flowforge-jtbd-*/pyproject.toml` files with `package = false`; `CLAUDE.md` | 30 domain packages are source/workspace members until E-48a rebrand or E-48b SME review. Starter content with citation anchors, not shipping packages. |
| S-21 | Compatibility matrix publication | `docs/workflow-framework-portability.md` KL-4 | `compat-matrix.json` is a proposed mechanism; exact format and CI publishing flow are not finalised. |
| S-22 | AI-assist diff format | `docs/workflow-framework-portability.md` KL-5; `docs/ai-design-assist.md` | AI draft and lint work, but the exact diff format beyond "unified diff" is still specified as open. |
| S-23 | Bulk fork of shared catalogs | `docs/workflow-framework-portability.md` KL-6 | `flowforge migrate-fork` is per-definition; operator-wide catalog forks are manual. |
| S-24 | Multi-runtime engine | `docs/workflow-framework-portability.md` KL-7 | Python and TypeScript expression evaluators have parity, but there is no supported JS/Deno workflow engine runtime. |
| S-25 | Designer CRDT collaboration | `docs/workflow-framework-portability.md` KL-8; [Yjs](../../research/scaffolded-capabilities/sources/yjs-crdt.md) | Comments and review helpers exist; concurrent editing is optimistic-locking only, no CRDT merge. |
| S-26 | Cross-bundle inheritance | `docs/workflow-framework-portability.md` KL-9 | JTBD bundles cannot reference external entities defined in another bundle. |
| S-27 | Generator TODO markers | `docs/workflow-framework-portability.md` KL-10 | Generated `// TODO(jtbd)` markers have no CI gate; hosts must add their own. |
| S-28 | Multi-database backends | `docs/workflow-framework-portability.md` KL-1; [PostgreSQL RLS](../../research/scaffolded-capabilities/sources/postgres-rls.md) | Postgres RLS adapter is real; alternative `RlsBinder` implementations and app-layer fallback are untested. |
| S-29 | GraphQL adapter | `docs/workflow-framework-portability.md` KL-2; [GraphQL over HTTP](../../research/scaffolded-capabilities/sources/graphql-http.md) | REST + WebSocket only; no GraphQL query/mutation/subscription surface. |
| S-30 | Durable execution portability | [Temporal event history](../../research/scaffolded-capabilities/sources/temporal-durable.md) | FlowForge has its own event log and replay, but no portable event-store adapter or cross-engine replay format. Marked `unverified` as a product requirement; the local implementation is real. |

| S-31 | JTBD drag-to-reorder | `js/flowforge-jtbd-editor/README.md` out-of-scope E-7; `docs/jtbd-editor-arch.md` | The job map is rendered and clickable but has no drag-to-reorder interaction. |
| S-32 | JTBD glossary and ontology overlay | `js/flowforge-jtbd-editor/README.md` out-of-scope E-8; `docs/jtbd-editor-arch.md` section 7.3; [SKOS](../../research/scaffolded-capabilities/sources/skos.md) | No term definitions, synonyms, collision resolution, or overlay rendering. |
| S-33 | Marketplace install from the JTBD editor | `js/flowforge-jtbd-editor/README.md` out-of-scope E-21; `python/flowforge-connectors/src/flowforge_connectors/registry.py` | The editor cannot browse, enable, or configure connectors; U10 builds the catalog API but no UI consumes it. |
| S-34 | Definition versioning UI | `docs/workflow-ed.md` section 2 "Versioning UI"; `js/flowforge-designer/src/{ForkButton,DiffViewer,ReviewPanel}.tsx` | Branch, diff and review primitives exist; promote/tag/pin-migration workflow is not assembled. |
| S-35 | Reporting, saved views and alerting | `docs/workflow-ed.md` section 5; `docs/process-intelligence.md`; `js/flowforge-ops-console/src/views.tsx` | Rollups, funnel, heatmap and stuck summary exist; saved views, scheduled reports, threshold alerts, anomaly detection and on-call routing are absent. |
| S-36 | JWT key-management UI | `docs/v0.2.0-plan-v0.md` section 12; `python/flowforge-fastapi/src/flowforge_fastapi/auth.py` | Extractor and revocation list exist; there is no issuance, rotation or revocation UI. |
| S-37 | Cross-domain JTBD discovery API | `docs/v0.2.0-plan-v0.md` section 12; [HNSW](../../research/scaffolded-capabilities/sources/hnsw.md) | Domain packages are independent; no query such as "find all JTBDs touching HIPAA" across bundles. |
| S-38 | Tokenised form portal URLs | `docs/workflow-ed-arch-review.md` open question 3; `python/flowforge-fastapi/src/flowforge_fastapi/router_runtime.py` | Initial context notes a `portal` source, but no signed short-lived URL flow exists. |
| S-39 | External i18n catalog storage | `docs/workflow-ed-arch-review.md` open question 4; `python/flowforge-cli/src/flowforge_cli/jtbd/generators/i18n.py` | Per-bundle generated catalogs exist; no host-editable external catalog or translation sync. |
| S-40 | Signed definition bundle portability | `docs/workflow-ed-arch-review.md` open question 5 | Signed JSON bundle recommendation is deferred; no signing/verification of exported workflow definitions. |

## Evidence method

1. `rg` for `TODO|FIXME|NotImplementedError|not implemented|placeholder|stub|no-op` over `python/`, `js/`, `docs/plans/`, `docs/audit/`, `docs/research/`.
2. Read the DSL status tables and the compiler rejection code.
3. Read `docs/workflow-framework-portability.md` §13 known limitations KL-1 to KL-10.
4. Read the capability status and world-class status ledgers for blocked rows.
5. Cross-check each candidate against source files; keep only rows with a concrete path.

Historical audits (`docs/research/adapter-packages-audit/README.md`,
`docs/research/strategic-packages-audit/README.md`) report that literal stub
markers in the shipping adapter packages were already removed. Those packages
are therefore not listed here merely for having had a stub in the past.
