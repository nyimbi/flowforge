# Scaffolded capability realisation plan

Status: proposed. Date: 2026-12-07.
Input: [INVENTORY.md](INVENTORY.md). Research:
[archived sources](../../research/scaffolded-capabilities/sources/INDEX.md).

This plan removes every scaffolded capability listed in the inventory. It is
written so an engineer who has not worked on FlowForge can implement a unit
without making design decisions. Where a decision was necessary, this plan
fixes it and names the reason. Do not substitute another library, module
name, error string, or test location without updating this plan first.

## 0. Shared implementation contract

Apply these rules to every unit.

1. Work one unit per commit. Commit message: `feat(<unit-slug>): <short title> (U<NN>)`.
2. Python uses tabs, Pydantic v2, `ConfigDict(extra="forbid")`, async I/O,
   and `str | None` typing. Models live in `views.py` when complex,
   otherwise in the module named by the unit. Logging helpers are `_log_`-prefixed.
3. New cross-package tests go in `tests/<layer>/`; per-package tests in
   `python/<pkg>/tests/` or `js/<pkg>/__tests__/`. No mocks except for LLM
   providers; use fakes with real objects and real SQLite/Postgres where the
   unit names them.
4. New Python modules must reach 100% statement and branch coverage in their
   package. New JS packages must pass `pnpm test`, `pnpm typecheck`, and
   `pnpm build` from `js/`.
5. Every documentation file must pass
   `docs-qa <file> --root .` with 0 errors, 0 warnings. Do not use em dashes.
6. After each unit run `bash scripts/check_all.sh`, `make audit-2026`, and
   `docs-qa` on changed docs. Record the command output in the unit's
   evidence section of the commit message.
7. Never change a ratchet baseline to make a gate pass. If a ratchet fires,
   change the code.
8. Names in this plan are final: module paths, class names, function names,
   JSON keys, event names, error messages, and test identifiers.
9. When a unit is externally blocked, implement everything that can be
   implemented locally, write the exact missing input into the unit's
   `BLOCKED_ON` section, and leave the capability marked blocked in
   `docs/research/sota-parity/CAPABILITY_STATUS.md`.

## 1. Phase A: finish declared DSL behaviour (S-01 to S-06)

### U01. Activate `hibernate` state and effect

**Goal.** Make `hibernate` an Executes kind instead of Rejected.

**Files.**

- `python/flowforge-core/src/flowforge/compiler/validator.py`
- `python/flowforge-core/src/flowforge/engine/fire.py`
- `python/flowforge-core/src/flowforge/engine/hibernate.py`
- `python/flowforge-core/src/flowforge/dsl/schema/workflow_def.schema.json` (regenerate via the repo's schema sync test)
- `docs/workflow-dsl-reference.md`
- `python/flowforge-core/tests/unit/test_hibernate_fire.py`

**Algorithm.**

1. In `compiler/validator.py`, remove `hibernate` from the rejected state-kind
   set and from the rejected effect-kind set. Accept `State.hibernate_seconds`
   only when `kind == "hibernate"`; otherwise raise
   `ValidationError("hibernate_seconds only allowed on hibernate states")`.
   Require a non-negative integer; `0` means wake by event only.
2. In `fire.py`, at state entry for `kind == "hibernate"`, call the existing
   `begin_hibernate(instance, state_def, now=...)` from `engine/hibernate.py`.
   Store its returned metadata under `instance.context["__hibernate__"]`.
   Record outbox envelope `wf.timer.armed` with
   `body = {"instance_id": ..., "timer_kind": "hibernate", "wake_at": ...}`
   when `hibernate_seconds > 0`.
3. The existing `engine/hibernate.py` already provides `begin_hibernate`
   (writes `HibernationRecord` into `context["__hibernate__"]` and appends a
   `hibernate:entered` history marker), `is_due_for_wake`, and
   `WakeScheduler.check_hibernations`. Do not reimplement them. Add
   `FireBlocked(reason="hibernate_pending", event=..., state=...)` for any
   event other than `wake` while the record has a future `wake_at`. Add
   `hibernate_pending` to `_KIND_TO_BLOCK_REASON` in `fire.py`.
4. On `event == "wake"`, call `is_due_for_wake(instance, now=now)`. When true,
   set `context["__hibernate__"]["woken_at"] = now.isoformat()` and let the
   normal transition selection continue. The existing `WakeScheduler` fires
   the `wake` event itself, so no new event name is introduced.
5. For the `hibernate` *effect*, write the same metadata into context and emit
   the same envelope. Do not change the instance state. This keeps the effect
   a fire-and-forget suspension marker.
6. Add `check_hibernations` to
   `python/flowforge-scheduler/src/flowforge_scheduler/service.py`: load
   instances whose current state kind is `hibernate`, build
   `HibernationCandidate` rows, and delegate to the existing
   `WakeScheduler.check_hibernations(candidates, now=..., tenant_id=...)`.
   The scheduler wrapper only does the DB read; the core class owns the fire
   decision.
7. Change the DSL reference state and effect tables from Rejected to Executes
   and document the `wake` event and `hibernate_pending` block reason in
   Runtime behaviour.

**Named tests.**

| Test id | Setup | Expected |
|---|---|---|
| `hibernate_state_executes` | `kind=hibernate`, `hibernate_seconds=60` | fire entry sets `__hibernate__.status=waiting`, emits `wf.timer.armed` |
| `hibernate_zero_waits_for_event` | `hibernate_seconds=0` | no envelope; only `wake` accepted |
| `hibernate_early_wake_blocked` | wake before `wake_at` | `FireBlocked.reason == "hibernate_pending"` |
| `hibernate_effect_marker` | transition with `hibernate` effect | context metadata set, state unchanged |
| `hibernate_bad_field` | `hibernate_seconds` on automatic state | `ValidationError("hibernate_seconds only allowed on hibernate states")` |

**Acceptance.** `docs/workflow-dsl-reference.md` lists `hibernate` as Executes;
all five named tests pass; cross-runtime fixture gains a hibernate case in
`tests/cross_runtime/fixtures/expr_parity_v2.json` only if expressions are
used, otherwise no fixture change.

### U02. Activate `co_signature` gate

**Goal.** Enforce co-signature from signed context evidence.

**Files.** `python/flowforge-core/src/flowforge/engine/gates.py`,
`python/flowforge-core/src/flowforge/dsl/workflow_def.py` (gate field
`signers: list[str]` is added with default `[]`),
`python/flowforge-core/tests/unit/test_gate_cosignature.py`,
`docs/workflow-dsl-reference.md`.

**Algorithm.**

1. Define the evidence shape in `context["__signatures__"]` as
   `dict[str, {"signed_by": str, "at": str, "kind": str}]` keyed by signer id.
2. `co_signature` gate reads `gate.signers` (default `[]`). If empty, fail
   closed with `GateDenial(kind="co_signature", detail="no signers declared")`.
3. For each required signer, require a key in `__signatures__` whose
   `signed_by` equals the signer, whose `kind` equals `"co_signature"`, and
   whose `at` parses as an ISO-8601 instant. Collect missing signers and return
   one denial with `detail="missing:" + ",".join(missing)`.
4. Do not trust a self-reported actor id; the host writes signatures only via
   `record_signature(instance, signer, kind)` in `engine/signatures.py`, which
   validates the principal through `RbacResolver`.
5. Remove `co_signature` from the compiler's rejected gate set. Add the gate
   to the reference table as Executes with fields `signers`.

**Named tests.** `cosignature_all_present`, `cosignature_missing_one`,
`cosignature_empty_signers_fails_closed`, `cosignature_wrong_kind`,
`cosignature_unsigned_cannot_be_forged`.

### U03. Activate `compliance` gate

**Goal.** Enforce a declared compliance regime from verified evidence.

**Files.** `engine/gates.py`, `engine/signatures.py` (add
`record_compliance_evidence`), `compiler/validator.py`,
`python/flowforge-core/tests/unit/test_gate_compliance.py`,
`docs/workflow-dsl-reference.md`.

**Algorithm.**

1. Add gate fields `regime: str` and `evidence_key: str` to `Gate`. Allowed
   regimes are the existing `docs/workflow-dsl-reference.md` enum:
   `GDPR, SOX, HIPAA, PCI-DSS, ISO27001, SOC2, NIST-800-53, CCPA`.
   Invalid regime fails validation with
   `ValidationError("unknown compliance regime: <value>")`.
2. Evidence lives in `context["__compliance__"][evidence_key]` as
   `{"regime": str, "verified_at": ISO str, "verified_by": str}`.
3. Gate passes only when `regime` matches, `verified_at` parses, and
   `verified_by` is non-empty. Otherwise deny with
   `detail="missing evidence for <regime>:<evidence_key>"`.
4. Hosts write evidence only through
   `record_compliance_evidence(instance, regime, evidence_key, verified_by, now)`
   in `engine/signatures.py`. That helper appends an audit event with kind
   `compliance.evidence_recorded`.
5. Remove `compliance` from rejected gate kinds and update the reference.

**Named tests.** `compliance_valid`, `compliance_regime_mismatch`,
`compliance_missing_evidence`, `compliance_bad_regime_rejected`,
`compliance_audit_written`.

### U04. Activate `custom_webhook` gate through a host port

**Goal.** Let a gate call a host-validated webhook without giving the engine
arbitrary HTTP access.

**Files.** `python/flowforge-core/src/flowforge/ports/webhook.py` (new),
`python/flowforge-core/src/flowforge/config.py` (`PORT_NAMES` gains
`"webhook"`), `python/flowforge-core/src/flowforge/testing/port_fakes.py`
(`FakeWebhookPort`), `engine/gates.py`, `compiler/validator.py`,
`python/flowforge-core/tests/unit/test_gate_custom_webhook.py`,
`docs/workflow-dsl-reference.md`.

**Algorithm.**

1. Define `WebhookPort` protocol with
   `async def check(self, *, url: str, method: str, headers: dict[str, str], body: dict[str, Any], instance: Instance) -> bool`.
   The engine never constructs HTTP requests directly.
2. Add gate fields `url: str`, `method: Literal["POST","GET"] = "POST"`, and
   `timeout_seconds: int = 5` (range 1 to 30). `url` must start with `https://`
   or be a host-registered `webhook://<name>` alias; validator rejects all
   other schemes with `ValidationError("webhook url must be https or webhook://")`.
3. Gate evaluator resolves the port from `flowforge.config`; if the port is
   unset, deny with `detail="WebhookPort not configured"` (fail closed).
4. Call `await port.check(...)` with a body containing `instance_id`,
   `state`, `event`, and `context` projections only for paths declared in
   `gate.projection_paths` (new field, default `[]`). A timeout or exception
   becomes a denial with `detail="webhook check failed"`.
5. Remove `custom_webhook` from rejected gate kinds and update the reference.

**Named tests.** `webhook_allow`, `webhook_deny`, `webhook_unconfigured`,
`webhook_bad_scheme`, `webhook_timeout`, `webhook_projection_only`.

### U05. Honor gate `policy` and `task_kind`

**Goal.** Make accepted gate fields load-bearing.

**Files.** `engine/gates.py`, `python/flowforge-core/tests/unit/test_gate_fields.py`,
`docs/workflow-dsl-reference.md`.

**Algorithm.**

1. For `kind == "approval"` with `policy == "1_of_1"` (default), require one
   approver matching `gate.tier`. For `"2_of_2"`, require two distinct
   approvers in `context["__approvals__"]`. For `"n_of_m"`, require
   `gate.n` approvals from at most `gate.m` candidate roles. For
   `"authority_tier"`, require an approver whose tier is at least
   `gate.tier`.
2. For `kind == "documents_complete"` with `task_kind` set, only documents
   whose descriptor has `task_kind` equal to the gate value count toward
   completeness; others are ignored.
3. For every other gate kind, a non-empty `policy` or `task_kind` is now a
   validation error: `ValidationError("policy only valid on approval gates")`
   or `ValidationError("task_kind only valid on documents_complete gates")`.
4. Update the reference table to list the read fields.

**Named tests.** `approval_1_of_1`, `approval_2_of_2_distinct`,
`approval_n_of_m`, `approval_authority_tier`, `documents_task_kind_filter`,
`policy_on_wrong_gate_rejected`.

### U06. Honor effect-level `retry`

**Goal.** Make `Effect.retry` control outbox dispatch.

**Files.** `engine/fire.py`, `python/flowforge-outbox-pg/src/flowforge_outbox_pg/worker.py`,
`python/flowforge-core/tests/unit/test_effect_retry.py`,
`python/flowforge-outbox-pg/tests/test_effect_retry.py`,
`docs/workflow-dsl-reference.md`.

**Algorithm.**

1. In phase 2, copy `effect.retry.model_dump()` into the outbox envelope body
   under key `effect_retry` when the effect emits an outbox row (`notify`,
   `fork_items`, `emit_signal`, `http_call`, `start_subworkflow`).
2. In the outbox worker, choose retry settings in this order:
   `body.effect_retry`, then `body.execution` (top-level policy), then worker
   defaults. Never merge fields across levels; the first level that exists
   wins for all fields.
3. Compute delay with
   `min(backoff_seconds * (backoff_multiplier ** (attempts - 1)), max_backoff_seconds)`
   plus deterministic jitter in `[0, jitter_seconds)` derived from
   `sha256(outbox_id) % 1000 / 1000 * jitter_seconds`.
4. Record `attempts`, `next_attempt_at`, and `last_error` on the outbox row.
   Twenty consecutive failures mark the row `dead` and emit audit
   `outbox.dead_lettered`.
5. Update the reference note: `retry` is now read; precedence is effect,
   execution, worker default.

**Named tests.** `effect_retry_wins`, `execution_policy_fallback`,
`worker_default_fallback`, `exponential_delay`, `jitter_deterministic`,
`dead_letter_after_20`.

## 2. Phase B: make protocol-only capabilities concrete (S-07 to S-12)

### U07. Concrete LLM embed and streaming adapters

**Goal.** Remove `NotImplementedError` from the shipped Claude provider path.

**Files.** `python/flowforge-jtbd/src/flowforge_jtbd/ports/llm.py`,
`python/flowforge-jtbd/src/flowforge_jtbd/ports/llm_claude.py`,
`python/flowforge-jtbd/src/flowforge_jtbd/ports/embedding_openai.py` (new),
`python/flowforge-jtbd/tests/unit/test_ports_llm_claude.py`,
`python/flowforge-jtbd/tests/unit/test_embedding_openai.py`,
`docs/ai-design-assist.md`.

**Algorithm.**

1. Fact check: `LlmProviderClaude.stream_chat` is already implemented over
   the Anthropic streaming context; do not rewrite it. `embed` is the only
   unsupported method, and it correctly explains that Claude has no
   first-party embedding API.
2. Split the contract: add `EmbeddingProvider(Protocol)` in `ports/llm.py`
   with `async def embed(self, text: str) -> list[float]` and
   `embedding_model_id(self) -> str`. Leave `LlmProvider` unchanged so no
   caller breaks. Add `LlmCapability(Enum)` with `GENERATE`, `EMBED`,
   `STREAM` and a `supports_capability(cap) -> bool` method on every adapter.
   Do not use `isinstance(provider, EmbeddingProvider)` for feature testing:
   the Claude adapter still declares `embed`, so a runtime-checkable protocol
   would report a false positive. `LlmProviderClaude.supports_capability(EMBED)`
   returns `False`; the new OpenAI adapter returns `True` for `EMBED`.
3. Implement `OpenAiEmbeddingProvider(model="text-embedding-3-small")` in
   `ports/embedding_openai.py`. POST to the official embeddings endpoint,
   validate a non-empty list of finite floats, and raise
   `LlmProviderError("invalid embedding")` otherwise. The API key comes from
   the environment, never from config files.
4. Update the JTBD recommender to feature-test with `supports_embed` and to
   persist `embedding_model_id` beside every vector. If no embedding provider
   is configured, fall back to lexical matching over the JTBD id and title.
5. Tests: `claude_stream_deltas`, `claude_stream_error`, `claude_no_embed_capability`,
   `openai_embed_vector`, `openai_invalid_vector`, `recommender_lexical_fallback`,
   `recommender_persists_model_id`.

**Acceptance.** The security audit C-03 row is closed with a test reference;
no shipped provider claims an embedding capability it does not have.

### U08. Declare OCR extras and make the default extractor real

**Goal.** `OcrConnector()` works without injection when extras are installed.

**Files.** `python/flowforge-connectors/pyproject.toml`,
`python/flowforge-connectors/src/flowforge_connectors/ocr.py`,
`python/flowforge-connectors/tests/test_integrations_p3.py`,
`docs/integrations-p3.md`.

**Algorithm.**

1. Add optional dependency group `ocr = ["Pillow>=11,<12", "pytesseract>=0.3,<1"]`.
2. Change `_default_extractor` to validate image bytes before OCR: reject
   fewer than 8 bytes or a missing magic header with
   `ValueError("image bytes too short or unknown format")`. Accept PNG, JPEG,
   GIF and TIFF by magic bytes.
3. Call `pytesseract.image_to_string(Image.open(BytesIO(image)), config="--psm 6")`.
   Strip trailing whitespace and return the text.
4. If imports fail, keep the existing informative `RuntimeError`; do not
   auto-install packages at runtime.
5. Tests: `ocr_default_png`, `ocr_default_unknown_format`,
   `ocr_default_missing_extras`, `ocr_injected_extractor_unchanged`.

### U09. Browser automation driver

**Goal.** Ship a real driver for `RpaConnector`.

**Files.** `python/flowforge-connectors/pyproject.toml` (extra `rpa = ["playwright>=1.55,<2"]`),
`python/flowforge-connectors/src/flowforge_connectors/rpa_playwright.py`,
`python/flowforge-connectors/tests/test_rpa_playwright.py`,
`docs/integrations-p3.md`.

**Algorithm.**

1. `PlaywrightRpaDriver(browser_name: Literal["chromium","firefox","webkit"] = "chromium", headless: bool = True)`.
   `async def start()` launches the browser and creates a context and page.
2. Map `click(selector)` to `page.click(selector, timeout=10_000)`,
   `fill(selector, value)` to `page.fill`, `press(key)` to
   `page.keyboard.press`, `capture()` to `page.screenshot(full_page=False)`.
3. Wrap every action in `try/except Exception` and raise `RpaDriverError`
   with the action name and selector; `RpaConnector` already converts that
   into `ConnectorResult(ok=False, error=...)`.
4. Add `async def close()` that closes context and browser; wire it through
   `ConnectorBase.__aexit__`.
5. Tests use a local `file://` HTML fixture with a button and an input; assert
   the input value after `fill`, the captured PNG starts with the PNG magic,
   and an unknown selector produces `ok=False`.

### U10. Marketplace catalog with remote manifests and tenant enablement

**Goal.** Replace the static catalog with a validated, extensible registry.

**Files.** `python/flowforge-connectors/src/flowforge_connectors/registry.py`,
`python/flowforge-fastapi/src/flowforge_fastapi/connectors_router.py` (new),
`python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/connector_enablement.py` (new),
`python/flowforge-sqlalchemy/alembic_bundle/versions/r13_connector_enablement.py` (new),
`python/flowforge-connectors/tests/test_registry_remote.py`,
`python/flowforge-fastapi/tests/test_connectors_router.py`,
`docs/integrations-p3.md`.

**Algorithm.**

1. Extend `ConnectorManifest` with `source: Literal["builtin","remote"]`,
   `health_check: str | None = None`, `version: str = "1.0.0"`,
   `enabled_by_default: bool = False`. Keep extra fields forbidden.
2. `ConnectorRegistry.load(remote_path: Path | None)`: read built-ins, then a
   JSON array from `remote_path` (default `FLOWFORGE_CONNECTOR_MANIFESTS`
   env var). Validate each entry with `ConnectorManifest.model_validate`.
   Duplicate ids raise `ManifestError("duplicate connector id: <id>")`.
3. `ConnectorRegistry.find(capability)` and `list(category)` keep their
   signatures and now also filter `enabled_by_default=False` only when
   `include_disabled=True` is passed.
4. Migration r13 creates `workflow_connector_enablement
   (tenant_id text, connector_id text, enabled bool, credentials_ref text,
   health text, updated_at timestamptz)` with primary key `(tenant_id, connector_id)`.
5. `SqlAlchemyConnectorEnablement` store with `enable`, `disable`, `get`,
   `list_for_tenant`, all tenant-scoped. Credentials are references to a
   secret store, never values.
6. Router `build_connectors_router(store, registry, principal_extractor, tenant_resolver)`
   exposes `GET /connectors`, `GET /connectors/{id}`,
   `POST /connectors/{id}/enable`, `POST /connectors/{id}/disable`,
   `GET /connectors/{id}/health`. Tenant from trusted resolver.
7. Health check calls a manifest-declared `health_check` path through a
   host-injected callable; absent checker returns `{"status": "unconfigured"}`.

**Named tests.** `registry_remote_manifest`, `registry_duplicate_rejected`,
`registry_include_disabled`, `enablement_tenant_isolation`,
`router_enable_disable`, `router_health_unconfigured`.

### U11. Wire telemetry into OTel and FastAPI

**Goal.** Product telemetry has a real sink and lifecycle.

**Files.** `python/flowforge-otel/src/flowforge_otel/telemetry_otel.py` (new),
`python/flowforge-otel/src/flowforge_otel/wiring.py`,
`python/flowforge-otel/src/flowforge_otel/__init__.py`,
`python/flowforge-fastapi/src/flowforge_fastapi/telemetry_router.py` (new),
`python/flowforge-fastapi/tests/test_telemetry_router.py`,
`docs/audit/ux-excellence.md`.

**Algorithm.**

1. `OtelTelemetrySink(meter_name="flowforge.product")` implements
   `async def __call__(self, events: Sequence[TelemetryEvent]) -> None`: for
   each event, emit counter `flowforge_product_event_total` with attributes
   `event`, `surface`, `result`; emit histogram
   `flowforge_product_duration_ms` when `duration_ms` is present. Raw
   session hashes are never attributes.
2. Add a separate `install_telemetry(sink: TelemetrySink, *, batch_size: int = 100)
   -> TelemetryCollector` in `wiring.py`. Do not change the return type of
   `install()`; existing hosts unpack two values. `install_telemetry`
   constructs `TelemetryCollector(sink, privacy=PrivacyFilter())`, assigns it
   to `config.telemetry`, and returns it for shutdown flushing.
3. Router `build_telemetry_router(collector, principal_extractor, tenant_resolver)`
   exposes `POST /telemetry/events` with body
   `{"events": [{"name": ..., "properties": ..., "consent": true}]}` and
   returns `{"accepted": int, "pending": int}`. It never accepts a session id
   from the body; the session hash comes from the authenticated principal and
   tenant via `sha256(salt + tenant + principal.user_id)[:16]`.
4. `GET /telemetry/health` returns collector pending count and sink status.
5. On FastAPI shutdown, call `await collector.flush()`.
6. Tests: `sink_emits_counters`, `router_consent_required`,
   `router_properties_allowlisted`, `router_session_from_principal`,
   `shutdown_flushes`.

### U12. MCP surface completion

**Goal.** Match the MCP 2025-11-25 tools contract and add transport choice.

**Files.** `python/flowforge-ai/src/flowforge_ai/mcp.py`,
`python/flowforge-ai/src/flowforge_ai/mcp_http.py` (new),
`python/flowforge-ai/tests/fixtures/mcp_http_server.py` (new),
`python/flowforge-ai/tests/test_mcp_http.py`,
`docs/integrations-p3.md`.

**Algorithm.**

1. In `StdioMcpTransport`, add cursor handling: `list_tools(cursor: str | None)`
   sends `params={"cursor": cursor}` and returns
   `(tools, next_cursor)` from `result.nextCursor`. Loop in
   `McpToolClient.list_tools()` until `nextCursor` is absent, max 100 pages.
2. Add `notifications/tools/list_changed` handler: when received, clear
   `_tools` and re-list on the next call. Store a `tools_generation` integer
   and expose it on `McpToolClient`.
3. Add `McpToolClient.confirm` callback parameter
   `(tool, arguments) -> Awaitable[bool]`, default `lambda: True`. Call it
   before `tools/call`; a False result raises `McpError("tool call declined")`.
   This implements the spec's human-in-the-loop guidance.
4. Add `StreamableHttpMcpTransport(url, *, authorization_header=None)` using
   `httpx.AsyncClient`, POST JSON-RPC with `Accept: application/json, text/event-stream`,
   parse either JSON or SSE frames, and expose the same `request/close`
   protocol. Ties and timeouts use `httpx.Timeout(30.0)`.
5. Add `resources/list`, `resources/read`, `prompts/list`, and `prompts/get`
   methods returning typed dataclasses `McpResource`, `McpPrompt`. No sampling
   in this unit; it remains explicitly out of scope.
6. Tests: `tools_pagination`, `list_changed_invalidates_cache`,
   `confirmation_declined`, `http_transport_json`, `http_transport_sse`,
   `resources_and_prompts`, `http_error_response`.

## 3. Phase C: product capability completion (S-13 to S-20)

### U13. SAML federation adapter

**Goal.** Support SAML 2.0 POST binding alongside OIDC.

**Files.** new package `python/flowforge-saml/` with `pyproject.toml`,
`src/flowforge_saml/{__init__,config,metadata,assertion,extractor}.py`,
`tests/test_saml_assertion.py`, plus `docs/integrations-p3.md` and
`docs/research/sota-parity/CAPABILITY_STATUS.md`.

**Algorithm.**

1. Dependencies in the new package: `signxml>=4,<5`, `cryptography>=45`,
   `defusedxml>=0.7`, `flowforge>=0.5`. Do not add `pysaml2`.
2. `SamlConfig` Pydantic model: `issuer`, `idp_entity_id`, `idp_sso_url`,
   `idp_certificate_pem`, `audience`, `clock_skew_seconds=60`.
3. `metadata_document(config)` builds an SP metadata XML element with the
   ACS URL `<issuer>/saml/acs` and `WantAssertionsSigned="true"`.
4. `verify_assertion(xml: bytes, config) -> dict`: parse with
   `defusedxml.ElementTree` (add dependency), verify the XML signature with
   `signxml.XMLVerifier().verify(data, x509_cert=config.idp_certificate_pem)`,
   then check `Issuer`, `AudienceRestriction`, `NotBefore`, `NotOnOrAfter`,
   and `InResponseTo` against a replay cache with 10-minute TTL. Any failure
   raises `FederationError` with the same message vocabulary as OIDC.
5. Map `NameID` to `Principal.user_id` and SAML `Attribute` elements named
   `roles` to `Principal.roles`. Unmapped attributes are ignored.
6. `SamlPrincipalExtractor` implements `PrincipalExtractor` and reads the
   base64 `SAMLResponse` form field via a FastAPI `Request`.
7. Tests sign a real assertion with a locally generated RSA key and verify:
   valid, expired, wrong audience, altered signature, replayed InResponseTo,
   role mapping.

**Blocked on external input:** an IdP entity id, SSO URL, signing certificate,
and audience for any real tenant. Local tests use generated credentials. Do
not claim production federation without that input.

### U14. Trained remaining-time model with deterministic inference

**Goal.** Replace the median heuristic with a versioned model artifact.

**Files.** `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/predictive.py` (new),
`scripts/train_remaining_time.py` (new), `scripts/site/...` not needed,
`python/flowforge-sqlalchemy/tests/test_predictive.py`,
`docs/process-intelligence.md`.

**Algorithm.**

1. Training input: `workflow_events` rows grouped by `(tenant_id, instance_id)`,
   sorted by `(occurred_at, seq)`. Convert each row to a pandas DataFrame row
   with columns `case:concept:name` (instance id), `concept:name` (event name),
   and `time:timestamp` (UTC datetime). Call
   `pm4py.ml.split_train_test(df, train_percentage=0.8, case_id_key="case:concept:name")`.
   Do not pass the `CaseEvent` dataclasses directly; PM4Py needs those column names.
2. Features, in fixed order: `prefix_length`, `elapsed_seconds`,
   `state_encoding` (one-hot over the ten most frequent states),
   `hour_of_day`, `day_of_week`, `variant_frequency`. The encoder vocabulary
   is sorted and stored in the artifact.
3. Model: `sklearn.linear_model.ElasticNet(alpha=0.1, l1_ratio=0.5)`, fitted
   on `log1p(remaining_seconds)`. Deterministic because the training rows are
   sorted by case id and the solver is fixed at `solver="saga", random_state=0`.
4. Artifact `model.joblib` plus `metadata.json` containing sha256, feature
   order, vocabulary, training window, and MAE on the held-out split.
   Store under `python/flowforge-sqlalchemy/models/remaining_time/<version>/`.
5. Inference loads the artifact once, applies the same encoder, predicts,
   applies `expm1`, clamps to `[0, 10 * max_observed_duration]`, and returns
   `{"seconds": float, "model_version": str, "fallback": false}`.
6. If no artifact is present or features are missing, call the existing
   `predict_remaining_seconds` heuristic and set `fallback: true`.
7. Drift monitor: compute population stability index between the training
   and last 7-day feature histograms; above 0.25 emit metric
   `flowforge_predict_drift` and keep the model but flag the response.
8. Keep the public function
   `predict_remaining_seconds(...)` unchanged so callers do not break; add
   `predict_remaining_time(events, *, tenant_id, model_version=None)`.

**Named tests.** `train_test_split_is_case_level`,
`feature_order_is_stable`, `artifact_hash_verified`, `inference_matches_fixture`,
`fallback_when_missing_artifact`, `drift_flag_above_threshold`.

### U15. BPMN 2.0 advanced constructs

**Goal.** Make the modeller's advanced BPMN elements executable rather than
only visually parsed.

**Files.** `js/flowforge-designer/src/modeller/bpmn/{parse,serialize,validate,fidelity}.ts`,
`python/flowforge-jtbd/src/flowforge_jtbd/importers/bpmn.py`,
`python/flowforge-core/src/flowforge/dsl/workflow_def.py`,
`docs/mobile-and-bpmn.md`.

**Algorithm.**

1. Event subprocess: parse `bpmn:subProcess[triggeredByEvent=true]` into a
   `State(kind="automatic", event_subprocess_body=<nested states>)`; the
   Python importer emits a `wf.signal` subscription and a dedicated
   `signal_wait` state with the subprocess name.
2. Compensation: map `bpmn:compensateEventDefinition` and boundary
   compensation handlers to the existing `compensate` effect with
   `compensation_kind = "<taskId>_compensation"`. Register the handler body
   as a saga step in `workflow_saga_steps`.
3. DMN decision task: map `bpmn:decisionTask` to a `gate` of kind `expr`
   whose expression is the decision table's ordered rule list compiled into
   nested `if` expressions. Record `dmn_decision_id` in state metadata.
4. Choreography: map `bpmn:callChoreography` to `start_subworkflow` with
   `participant_binding` metadata. Execution semantics are cross-process
   message flows; the engine emits `wf.signal` envelopes, which hosts route.
5. Extend `fidelity.ts` with a `supported` list so the report distinguishes
   parsed, mapped, and executable elements.
6. Add round-trip fixtures for each construct in
   `js/flowforge-designer/__tests__/modeller/bpmn-full.test.ts` and Python
   fixtures in `python/flowforge-jtbd/tests/ci/test_bpmn_importer_edges.py`.

**Acceptance.** No standard BPMN 2.0 flow object appears in `unsupported`;
the four new constructs have executable state/effect mappings and tests.

### U16. UX research validation

**Goal.** Produce real SUS, funnel and heatmap evidence without fabricating data.

**Files.** `python/flowforge-fastapi/src/flowforge_fastapi/research_router.py` (new),
`js/flowforge-ops-console/src/SusSurvey.tsx` (new),
`docs/research/ux-study/README.md` (new),
`docs/audit/ux-excellence.md`.

**Algorithm.**

1. Survey UI: ten SUS items, 1 to 5 radio inputs, one Submit button,
   `aria-label` on each group, validation that all ten are answered. POST to
   `/research/sus` with no user id; consent recorded as a boolean in the
   request.
2. `SusAnswer` already enforces ten integers; store only the computed score,
   grade band, surface, and `created_at` in `workflow_research_sus`
   (migration r14). Never store raw answers if the consent flag is false.
3. Scoring follows Brooke: odd items `answer - 1`, even items `5 - answer`,
   sum times 2.5. Grade bands follow Lewis and Sauro: A+ 84.1+, A 80.8+,
   B 74.1+, C 65.0+, F below 51.6.
4. Funnel and heatmap data come from `funnel_counts` and `heatmap_bins` over
   consented telemetry only; report is
   `GET /research/report?since=&until=` returning counts, not raw points.
5. Study protocol in `docs/research/ux-study/README.md`: recruit at least 10
   participants, same task script, record score distribution and qualitative
   notes, and mark the study `complete` only when the signed CSV and report
   are committed.

**Blocked on external input:** consenting participants. Keep the row
research-deferred until the study artifacts exist.

### U17. Manual screen-reader pass

**Goal.** Run and record the human NVDA/VoiceOver pass that the spec reserves.

**Files.** `docs/audit-2026/screen-reader-checklist.md` (new),
`docs/plans/sota-parity/FINAL_AUDIT.md`,
`docs/audit/ux-excellence.md`.

**Algorithm.**

1. Checklist has one row per view: dashboard overview, instances, instance
   detail, tasks, audit, designer canvas, JTBD editor, mobile inbox.
2. Each row lists exact keystrokes and expected announcements, for example
   "NVDA + F7 opens Elements List; verify exactly one `main` landmark",
   "Tab from skip link reaches Theme button before nav links",
   "VoiceOver VO+U opens Rotor; verify table caption and column headers are announced".
3. A human tester fills tester name, date, OS/browser/SR versions, pass/fail,
   and observed announcement. Any fail becomes an audit finding with a test.
4. Update `FINAL_AUDIT.md` row only after the signed checklist is committed.
   Automated axe results do not substitute for the human row.

**Blocked on external input:** a human tester with NVDA and VoiceOver. Do not
claim a pass without the signed artifact.

### U18. Native mobile binaries

**Goal.** Ship signed App Store and Play Store builds from the existing PWA logic.

**Files.** new `js/flowforge-mobile-native/` with `app.json`, `eas.json`,
`app/_layout.tsx`, `app/tasks.tsx`, `src/offline.ts` re-export from
`@flowforge/mobile`, `docs/mobile-and-bpmn.md`, `.github/workflows/mobile-release.yml`.

**Algorithm.**

1. Use Expo with `expo-router`. Pin the SDK version by running
   `pnpm dlx create-expo-app@latest flowforge-mobile-native --template`
   once, then commit the generated `app.json` and `package.json`; the SDK
   version in `app.json` is the fixed version for this unit and must be
   recorded in `docs/mobile-and-bpmn.md`. Do not upgrade mid-unit. Share the
   offline queue by importing `enqueue/readQueue/syncQueue` from
   `@flowforge/mobile`; replace `localStorage` with `AsyncStorage` via an
   adapter object that satisfies the same `Storage` shape.
2. Screens: task list, task detail with Claim and Complete buttons, sync
   status banner, offline indicator using `@react-native-community/netinfo`.
3. `eas.json` defines `development`, `preview`, and `production` profiles;
   production uses automatic signing.
4. Workflow builds with `eas build --platform all --profile production` and
   submits with `eas submit --platform all`, guarded by
   `secrets.EXPO_TOKEN` and store credentials. No secret is committed.
5. Tests run the shared queue under the AsyncStorage adapter with three
   cases: enqueue offline, replay on reconnect, keep failures.

**Blocked on external input:** Apple Developer account, Google Play developer
account, signing credentials, and `EXPO_TOKEN`. Do not claim store presence
before a published release URL exists.

### U19. Managed SaaS control plane

**Goal.** Provide a deployable multi-tenant hosted path.

**Files.** `deploy/operator/` with a CRD `flowforge tenants`, controller
`src/controller.py`, `deploy/helm/flowforge/values.saas.yaml`,
`docs/saas-deployment.md`, `docs/research/sota-parity/CAPABILITY_STATUS.md`.

**Algorithm.**

1. CRD `FlowForgeTenant` spec fields: `tenantId`, `plan`, `databaseRef`,
   `redisRef`, `signingSecretRef`, `resourceQuota`. Status fields:
   `phase`, `conditions`, `endpoint`.
2. Implement the controller with `kopf>=1.36,<2` (Python Kubernetes operator
   framework) so no watch/retry loop is hand-written. The reconcile handler
   is `@kopf.on.create("flowforge.dev", "v1", "flowforgetenants")` plus an
   `@kopf.on.update` with identical body. Create namespace, Secret references (never
   copy secret values), Postgres schema plus RLS policy for the tenant, a
   Deployment pinned to the released image, a Service, and an Ingress with
   the tenant subdomain. Apply idempotently with labeled resources.
3. Provisioning is a durable workflow in FlowForge itself: states
   `draft -> provisioning -> ready -> suspended -> deleted`, with outbox
   effects for each infrastructure call and compensation that deletes
   partially created resources.
4. Billing: Stripe metered usage records keyed by tenant and metric
   `flowforge_active_instances`; monthly reconciliation job writes invoices.
   Stripe keys come from secrets, never config files.
5. SLO: 99.9% availability target, error budget alert at 25% burn, runbook
   with rollback to previous image tag.
6. Tests use a fake Kubernetes client and a fake Stripe client with recorded
   calls; assert idempotent reconcile, compensation on failure, and no
   secret values in logs.

**Blocked on external input:** cloud account, domain/DNS, Stripe account,
on-call roster. Keep `Managed SaaS` marked externally blocked until a real
tenant has been provisioned and billed.

### U20. Graduate the 30 domain JTBD packages

**Goal.** Decide and record the fate of each `package=false` domain library.

**Files.** one `docs/research/domain-graduation/<domain>.md` per package,
`python/flowforge-jtbd-*/pyproject.toml`, `CHANGELOG.md`,
`docs/research/sota-parity/CAPABILITY_STATUS.md`.

**Algorithm.**

1. For each domain, run `uv run pytest python/flowforge-jtbd-<domain>/tests -q`
   and count real JTBD definitions, citation anchors, and SME name.
2. If the package has no reviewed SME and only citation anchors, rebrand the
   distribution name to `flowforge-jtbd-<domain>-starter` and keep
   `package=false`. If it has a named SME and reviewed content, set
   `package=true`, version `0.5.0`, and add the SME signoff row with date and
   commit sha.
3. Add a CI test that asserts every `package=true` domain has a signoff row
   and every `package=false` domain carries the `-starter` name.
4. Update `CLAUDE.md` and the capability status row with the resulting counts.

**Acceptance.** No domain package remains in an unnamed scaffold state; every
row has either a starter rebrand or a shipping signoff.

## 4. Phase D: remaining portability, tooling and editor gaps (S-21 to S-40)

### U21. Compatibility matrix

**Goal.** Publish a real `compat-matrix.json` instead of a proposal.

**Files.** `scripts/ci/generate_compat_matrix.py` (new),
`scripts/ci/check_compat_matrix.py` (new), `docs/compat-matrix.md` (new),
`.github/workflows/audit-2026-dom-baselines.yml`.

**Algorithm.**

1. Input: each shipping package `pyproject.toml` name, version, and
   `requires-python`; each JS package name and version.
2. Output JSON with keys `schema_version: 1`, `generated_by`, `python`,
   `packages`, `js_packages`, `matrix` where each matrix row is
   `{package, version, requires_python, compat: ["3.11","3.12","3.13"]}`.
3. Exact version negotiation rule: a package is compatible with a Python
   version when `requires-python` contains it and its own tests pass on that
   interpreter in CI. If a row lacks a CI job, compat is `["untested"]`.
4. `check_compat_matrix.py` regenerates and diffs; CI fails on drift.
5. Publish `docs/compat-matrix.md` with a rendered table and a link to the
   JSON artifact.

### U22. Formal AI-assist diff format

**Goal.** Replace "unified diff" with a specified, testable format.

**Files.** `docs/ai-design-assist.md`,
`python/flowforge-ai/src/flowforge_ai/draft.py`,
`python/flowforge-ai/tests/test_draft_diff.py`.

**Algorithm.**

1. Response is JSON with keys `unified_diff: str`, `rationale: list[str]`,
   `jtbd_ids: list[str]`, `generator_versions: dict[str,str]`,
   `applies_cleanly: bool`.
2. `unified_diff` must be produced by `difflib.unified_diff(old, new, fromfile, tofile, n=3)`.
   Parse it back with a strict parser; a line not starting with space, `+`,
   `-`, `@@`, `---`, or `+++` is rejected with `DraftInvalid("bad diff line")`.
3. `applies_cleanly` is computed by applying the diff to the original files
   in memory and comparing hashes; never trust the model's boolean.
4. Never auto-apply. The CLI prints the diff and requires `--apply` with a
   explicit target path.
5. Tests: `diff_round_trip`, `bad_diff_line`, `apply_hash_mismatch`,
   `model_boolean_ignored`.

### U23. Bulk catalog forking

**Goal.** Fork all JTBDs for a tenant in one deterministic command.

**Files.** `python/flowforge-cli/src/flowforge_cli/commands/jtbd_fork.py`,
`python/flowforge-cli/tests/test_jtbd_fork_bulk.py`,
`docs/jtbd-user-guide.md`.

**Algorithm.**

1. Extend `jtbd fork` with `--all --tenant <id> --out <dir>`.
2. Load every bundle from `--source` (default current directory), sort by
   `bundle.id`, and fork each into `<out>/<tenant>/<bundle.id>.json`.
3. Provenance writes `forked_from`, `forked_at`, `tenant_id`, and a sha256 of
   the source bundle into each output. Re-running produces identical bytes
   except `forked_at`; add `--fixed-now <iso>` for byte-identical CI use.
4. Any duplicate id across sources raises `ForkError("duplicate jtbd id")`;
   no partial writes, use a temp directory and rename on success.
5. Tests: `bulk_fork_all`, `bulk_fork_deterministic`, `bulk_fork_duplicate`,
   `bulk_fork_no_partial_write`.

### U24. Supported TypeScript engine runtime

**Goal.** Provide a JS/Deno workflow engine with expression parity.

**Files.** new `js/flowforge-ts-engine/` package with
`src/{fire,guards,effects,snapshot,index}.ts`, `__tests__/parity.test.ts`,
`js/pnpm-workspace.yaml`, `docs/workflow-framework-portability.md`.

**Algorithm.**

1. Port the two-phase fire from `python/flowforge-core/src/flowforge/engine/fire.py`
   verbatim in structure: phase 1 selects one transition, phase 2 writes a
   snapshot and effect list. Determinism uses the same transition priority
   tie-break `(priority, id)`.
2. Consume the same DSL schema JSON; generate TS types from it with the
   existing `js/flowforge-types` generator.
3. Replay fixtures: reuse `tests/cross_runtime/fixtures/expr_parity_v2.json`
   and add `tests/cross_runtime/fixtures/fire_parity_v1.json` with 20 cases
   covering guards, gates, forks, timers and effects.
4. CI compares Python and TypeScript outputs byte-for-byte after canonical
   JSON sorting. A mismatch fails the gate.
5. Document the runtime as supported with a compatibility table; remove KL-7.

### U25. CRDT collaboration in the designer

**Goal.** Replace optimistic locking with conflict-free concurrent editing.

**Files.** `js/flowforge-designer/src/collab/{yjsDoc,provider,presence}.ts` (new),
`js/flowforge-designer/package.json`, `js/flowforge-designer/__tests__/collab.test.ts`,
`docs/workflow-ed-arch.md`.

**Algorithm.**

1. Add dependency `yjs` and `y-websocket`. Do not add Automerge.
2. Model the workflow as Yjs shared types: `Y.Map` for states keyed by state id,
   `Y.Map` for transitions keyed by transition id, and `Y.Array` for ordered
   UI positions. Each node is a plain JSON object, so the existing Designer
   store can subscribe to `Y.Map.observeDeep`.
3. Sync via `WebsocketProvider(url, room, doc)`; room name is
   `tenant/<tenantId>/workflow/<workflowId>`. Presence stores user id, color,
   and selected node id in an `awareness` map.
4. On load: apply remote update, then convert Yjs state to `WorkflowDef` via
   a pure `fromYDoc(doc)` function. On local edit: mutate Yjs first, then let
   the observer update React state. Never write React state directly into Yjs
   in a render cycle.
5. Conflict test: two clients insert a state with the same id concurrently;
   assert convergence after exchanging updates. Second test: concurrent
   position moves converge. Third test: offline updates exchanged later
   converge.
6. Keep the existing save/publish flow: export `WorkflowDef` from Yjs and
   POST it through the host API.

### U26. Cross-bundle inheritance

**Goal.** Allow a JTBD bundle to reference entities defined in another bundle.

**Files.** `python/flowforge-jtbd/src/flowforge_jtbd/dsl/spec.py`,
`python/flowforge-jtbd/src/flowforge_jtbd/dsl/resolver.py` (new),
`python/flowforge-cli/src/flowforge_cli/commands/validate.py`,
`python/flowforge-cli/tests/test_cross_bundle_refs.py`,
`docs/jtbd-user-guide.md`.

**Algorithm.**

1. Add field `project inherits: list[str] = []` where each entry is
   `<package-id>@<version>:<bundle-path>`, validated by regex
   `^[a-z][a-z0-9_]*@\d+\.\d+\.\d+:.+\.json$`.
2. `resolve_bundle(path, roots)` loads parents, sorts topologically by
   `(package, version, path)`, detects cycles with DFS color marking, and
   raises `ResolutionError("inheritance cycle: <chain>")`.
3. Merge rule: child keys override parent keys by name; `data_capture` and
   `documents_required` are merged by id with child precedence; `shared.roles`
   is a set union. Provenance records the source path for every merged item.
4. The generator consumes the resolved bundle, never the raw one. Output
   sidecar `inheritance.json` lists parents, hashes, and merge count.
5. Tests: `inheritance_merge`, `child_precedence`, `cycle_detected`,
   `missing_parent`, `generator_uses_resolved_bundle`.

### U27. Generator markers gate

**Goal.** Fail CI when generated code still contains unresolved markers.

**Files.** `scripts/ci/ratchets/no_generated_todo.sh` (new),
`scripts/ci/ratchets/baseline.txt` if needed with justification,
`scripts/check_all.sh`, `docs/jtbd-generation.md`.

**Algorithm.**

1. Ratchet scans `examples/*/generated/` with
   `git grep -n -E 'TODO\(jtbd\)|TODO\(generated\)|FIXME\(jtbd\)'`.
2. Any match fails with message
   `no_generated_todo: unresolved generator marker at <path>:<line>`.
3. The generator must emit a marker only when it cannot synthesize a value;
   each marker text must include the field name and reason. Add a generator
   test that asserts no marker appears in the insurance example.
4. Add the ratchet to step 10 of `scripts/check_all.sh` next to the other
   ratchets. No baseline exceptions unless an architect signs the row.

### U28. RLS backends for other databases

**Goal.** Support SQLite for local dev and add a documented app-layer fallback.

**Files.** `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/rls_sqlite.py` (new),
`python/flowforge-sqlalchemy/tests/test_rls_sqlite.py`,
`docs/workflow-framework-portability.md`.

**Algorithm.**

1. `SqliteRlsBinder` implements `RlsBinder` by injecting a deterministic
   `tenant_id = :tenant` predicate into queries built through a thin query
   builder. It never rewrites raw SQL strings.
2. `bind(session, tenant_id)` stores the tenant on `session.info["tenant_id"]`.
   SQLite has no RLS, so the binder does not pretend to set a GUC. It exposes
   `TenantScopedSession`, a thin wrapper whose `execute(statement)` calls
   `assert_tenant_scoped` before delegating to the real session.
3. `assert_tenant_scoped(statement, tenant_id)` inspects the compiled
   statement's bind parameters for a `tenant_id` key equal to the session
   tenant; a statement without it raises `RlsViolation("tenant predicate missing")`.
   All repository functions in this adapter must use `TenantScopedSession`;
   using a raw session in a test is a failure.
4. Tests: `sqlite_tenant_isolation`, `missing_predicate_rejected`,
   `postgres_binder_unchanged`, `fallback_logged`.
5. Update KL-1: Postgres remains the production backend; SQLite is explicit
   dev-only fallback, not a claim of multi-DB production parity.

### U29. GraphQL adapter

**Goal.** Expose workflow operations as GraphQL queries and mutations.

**Files.** new package `python/flowforge-graphql/` with
`src/flowforge_graphql/{schema,resolvers,dataloaders,router}.py`,
`tests/test_graphql.py`, `docs/workflow-framework-portability.md`.

**Algorithm.**

1. Dependencies: `strawberry-graphql[fastapi]>=0.250`, `flowforge-fastapi`.
2. Schema types: `Instance`, `Task`, `AuditEvent`, `WorkflowDefinition`,
   and inputs `FireInput`, `ClaimTaskInput`, `CompleteTaskInput`. Derive
   field lists from the existing FastAPI response models, not from a second
   hand-written schema.
3. Queries: `instance(id)`, `instances(state, cursor, limit)`, `tasks(status, scope, cursor, limit)`, `audit(kind, since, limit)`.
   Mutations: `fire(instanceId, input)`, `claimTask(id, expectedVersion)`,
   `completeTask(id, input)`. Every resolver calls the existing service
   function; no duplicated business logic.
4. Use `strawberry.dataloader.DataLoader` created per request and keyed by
   `(tenant_id, instance_id)`. Its batch function issues one
   `WHERE id IN (...)` query and returns results in key order; this is the
   documented N+1 avoidance mechanism for GraphQL resolvers. Register the
   loader in the Strawberry context, not on a module-level singleton.
5. Tenant and principal come from the same trusted resolvers as the REST
   routers. A request without them fails with GraphQL error
   `tenant resolver missing` and status 401 at the HTTP layer.
6. Subscriptions are out of scope for this unit; document that WebSocket
   transport is still only the existing `ws.py` surface.
7. Tests: `query_instance`, `query_instances_cursor`, `mutation_fire`,
   `mutation_claim_conflict`, `dataloader_batching`, `unauthenticated_rejected`.

### U30. Portable event-store format

**Goal.** Make replay portable across hosts and engines.

**Files.** `python/flowforge-core/src/flowforge/replay/event_log.py` (new),
`docs/workflow-framework-portability.md`,
`tests/cross_runtime/fixtures/event_log_v1.json` (new),
`python/flowforge-core/tests/unit/test_event_log_portability.py`.

**Algorithm.**

1. Define canonical event-log JSON Schema v1 with required keys
   `schema_version`, `instance_id`, `def_key`, `def_version`, `events`,
   where each event has `seq`, `event`, `from_state`, `to_state`,
   `occurred_at`, and `payload` (canonical JSON, sorted keys).
2. `export_event_log(session, instance_id, tenant_id) -> dict` reads
   `workflow_events` ordered by `seq` and writes the canonical document.
   `import_event_log(document, session, tenant_id)` validates then inserts
   rows idempotently keyed by `(tenant_id, instance_id, seq)`.
3. Replay uses the canonical document only. Add
   `flowforge replay --event-log <file>` alongside the existing `--def` path.
4. Cross-runtime fixture: 10 event logs replayed in Python and TypeScript;
   compare final instance state hashes.
5. Mark the capability `Implemented` only after the cross-runtime gate is
   green; until then keep the `unverified` product-requirement note.


## 5. Phase E: editor and host-surface completion (U31 to U40)

### U31. Job map drag-to-reorder

**Goal.** Complete E-7 so authors can reorder JTBD boxes by dragging.

**Files.** `js/flowforge-jtbd-editor/src/JobMap.tsx`,
`js/flowforge-jtbd-editor/src/layout.ts`,
`js/flowforge-jtbd-editor/__tests__/editor.test.tsx`,
`js/flowforge-jtbd-editor/README.md`.

**Algorithm.**

1. Add `onReorder?: (orderedIds: string[]) => void` to `JobMapProps`. Keep
   the existing pure `layoutJobMap(bundle)` as the source of initial positions.
2. On `pointerdown` on a node with `data-testid^="ff-jobmap-node-"`, record
   `dragId` and the pointer x/y. On `pointermove`, set a local `dragOffset`
   state and render the node at `x + dx`, `y + dy` without mutating props.
3. On `pointerup`, compute the target column by rounding `(x + dx - FIRST_NODE_X) / NODE_X_GAP`
   and the target row within that lane by rounding `(y + dy - NODE_Y_OFFSET) / LANE_HEIGHT`.
   Clamp to `[0, laneCount-1]` and `[0, maxRowInLane]`.
4. Build `orderedIds` by removing `dragId` from its source lane and inserting
   it at the target index. Call `onReorder(orderedIds)` exactly once. Reset
   local drag state.
5. `JtbdEditor` passes `onReorder` that uses the existing `updateSelectedDependency`
   pattern to persist order in `bundle.jtbds` and calls `onChange`.
6. Keyboard equivalent: when a node has focus, `Alt+ArrowLeft/Right` moves it
   one column and `Alt+ArrowUp/Down` one row. Announce the new position via
   an `aria-live="polite"` element.
7. Remove "Drag-to-reorder (E-7)" from the README out-of-scope list.

**Named tests.** `drag_reorder_same_lane`, `drag_reorder_cross_lane`,
`drag_clamped_at_edges`, `keyboard_reorder`, `reorder_persists_on_change`.

### U32. Glossary and ontology overlay

**Goal.** Complete E-8 with SKOS-based term definitions and collision handling.

**Files.** `js/flowforge-jtbd-editor/src/glossary.ts` (new),
`js/flowforge-jtbd-editor/src/GlossaryOverlay.tsx` (new),
`js/flowforge-jtbd-editor/src/JobMap.tsx`,
`python/flowforge-jtbd/src/flowforge_jtbd/dsl/spec.py` (add `project.glossary_path`),
`js/flowforge-jtbd-editor/__tests__/glossary.test.tsx`,
`docs/jtbd-editor-arch.md`.

**Algorithm.**

1. Glossary file is SKOS RDF/XML or Turtle at `project.glossary_path`, loaded
   through a host-injected `fetchGlossary(path) -> Promise<GlossaryTerm[]>`.
   Each term has `id`, `preferredLabel`, `altLabels: string[]`, `definition`,
   and `broader: string[]`.
2. Build an index from lowercased label to term ids. When a JTBD title or
   success criterion contains a label, annotate it; when a label maps to one
   term, show definition on hover/focus. When it maps to two or more, show all
   matching preferred labels and let the author choose the canonical one; the
   choice is stored in `bundle.glossary_choices: dict[str,str]`.
3. For three or more collisions, list every definition and require an explicit
   choice; do not auto-pick. This closes architecture finding A-8.
4. Rendering uses a positioned `<aside aria-label="Glossary">` next to the
   job map; entries are buttons with `aria-expanded` and a definition panel.
5. Tests: `single_term_annotation`, `two_way_collision_choice`,
   `three_way_collision_no_autopick`, `choice_persisted`,
   `missing_glossary_fails_soft` (no overlay, debug log, no thrown error).

### U33. Marketplace install from the JTBD editor

**Goal.** Let an author browse and enable connectors discovered by U10.

**Files.** `js/flowforge-jtbd-editor/src/ConnectorPanel.tsx` (new),
`js/flowforge-jtbd-editor/src/Editor.tsx`,
`js/flowforge-jtbd-editor/__tests__/connector_panel.test.tsx`,
`js/flowforge-jtbd-editor/README.md`.

**Algorithm.**

1. Add `connectorApi` to `JtbdEditorProps`: object with
   `list(): Promise<ConnectorManifestView[]>`,
   `enable(id, credentialsRef): Promise<void>`,
   `disable(id): Promise<void>`, and `health(id): Promise<{status: string}>`.
   The host supplies it from the U10 router; no fetch URL is hard-coded.
2. Toolbar gains a `Connectors` button that opens a right-hand panel with a
   search input, category filter, and one row per manifest showing name,
   category, capabilities, required credentials, and health.
3. `Enable` is disabled until every required credential has a non-empty
   reference string. The reference is a secret-store key, never a secret.
4. On enable/disable failure, show an inline `role="alert"` with the server
   detail and keep the previous state. On success, refresh health.
5. Remove "Marketplace install (E-21)" from the README out-of-scope list.
6. Tests: `list_and_filter`, `enable_requires_credentials`,
   `enable_failure_keeps_state`, `health_refresh`, `disable_success`.

### U34. Definition versioning

**Goal.** Assemble the version lifecycle from existing designer primitives.

**Files.** `js/flowforge-designer/src/Designer.tsx`,
`js/flowforge-designer/src/versioning.ts` (new),
`js/flowforge-designer/__tests__/versioning.test.tsx`,
`docs/workflow-ed.md`.

**Algorithm.**

1. Reuse `ForkButton` for `Branch from published version`: it posts a new
   draft with `based_on = <version>` and `def_key` unchanged.
2. Reuse `DiffViewer` for side-by-side visual diff. Compute the diff from two
   `WorkflowDef` documents by stable id sets: added, removed, and changed
   nodes/edges. Highlight with `data-diff="added|removed|changed"`.
3. `Promote draft to review` calls the host API
   `POST /definitions/<key>/promote` with `from_version` and `actor`; the
   publish action requires an approval gate provided by the host, never a
   client-side boolean.
4. `Tag release` writes semver (`MAJOR.MINOR.PATCH`) into `definition.version`
   and into a signed tag record from U40.
5. `Pin instance migrations` renders a table of old versions with choices
   `auto_upgrade` or `stay_on_version`; the host stores the choice per version.
6. Tests: `branch_creates_draft`, `diff_added_removed_changed`,
   `promote_requires_host_approval`, `tag_semver`, `migration_pin_persists`.

### U35. Reporting, saved views and alerting

**Goal.** Complete the operator reporting surface from `docs/workflow-ed.md` section 5.

**Files.** `js/flowforge-ops-console/src/Reports.tsx` (new),
`js/flowforge-ops-console/src/Alerts.tsx` (new),
`python/flowforge-fastapi/src/flowforge_fastapi/reports_router.py` (new),
`python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/rollup.py`,
`python/flowforge-sqlalchemy/alembic_bundle/versions/r15_saved_views.py` (new),
`js/flowforge-ops-console/__tests__/reports.test.tsx`.

**Algorithm.**

1. Saved views table r15: `(tenant_id, view_id, name, query_json, created_by, updated_at)`
   with primary key `(tenant_id, view_id)`. `query_json` is validated with a
   frozen allow-list of keys: `state`, `def_key`, `since`, `until`, `metric`.
2. Reports query the existing `workflow_metrics_rollup`: volume, throughput,
   cycle time (sum of dwell seconds divided by exited count), lead time
   (first entry to terminal), compliance counts (`breach_count`,
   `failure_count`), and forecast (linear regression over the last 28 daily
   buckets using ordinary least squares, no external ML dependency).
3. Threshold alerts: rule fields `metric`, `operator`, `threshold`,
   `window_minutes`, `route`. Evaluate each rule every 60 seconds from the
   rollup and emit `wf.notify` outbox envelopes. Anomaly detection flags a
   volume outside `mean ± 3 * standard deviation` over 28 buckets.
4. On-call routing comes from a host-injected `RoutingPort`; no pager
   credentials are stored in the repository.
5. Tests: `saved_view_round_trip`, `saved_view_rejects_unknown_key`,
   `cycle_time_formula`, `forecast_ols_fixture`, `threshold_alert_emitted`,
   `anomaly_flag`, `routing_port_required`.

### U36. Key management

**Goal.** Close the v0.2 backlog item for token issuance and rotation.

**Files.** `js/flowforge-ops-console/src/Keys.tsx` (new),
`python/flowforge-fastapi/src/flowforge_fastapi/keys_router.py` (new),
`python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/key_store.py` (new),
`python/flowforge-sqlalchemy/alembic_bundle/versions/r16_key_metadata.py` (new),
`docs/audit-2026/SECURITY-NOTE.md`.

**Algorithm.**

1. Key metadata table r16: `(tenant_id, key_id, algorithm, public_key_pem,
   created_at, rotated_at, revoked_at, status)`; private keys and signing
   secrets are never stored here. The signing secret stays in the host secret
   manager.
2. `POST /keys` generates an RSA-2048 keypair in memory, stores only the
   public key, and returns `key_id` plus the public key. `POST /keys/{id}/rotate`
   creates a new key with `rotated_at` set on the old one. `POST /keys/{id}/revoke`
   writes `revoked_at` and updates the existing `RevocationList`.
3. JWKS endpoint `GET /.well-known/jwks.json` returns non-revoked public keys
   in RFC 7517 format with `kid`, `kty`, `n`, and `e`.
4. UI lists keys with status, age, and Rotate/Revoke buttons, each requiring a
   typed confirmation of the `key_id`. Every action is audit logged with kind
   `key.<action>`.
5. Tests: `generate_stores_only_public`, `rotate_preserves_old_for_verification`,
   `revoke_removes_from_jwks`, `confirmation_required`, `audit_written`,
   `no_secret_in_logs`.

### U37. Semantic search service

**Goal.** Answer queries such as "find all JTBDs touching HIPAA" across bundles.

**Files.** `python/flowforge-jtbd/src/flowforge_jtbd/discovery.py` (new),
`python/flowforge-fastapi/src/flowforge_fastapi/discovery_router.py` (new),
`python/flowforge-cli/src/flowforge_cli/commands/jtbd_discover.py` (new),
`tests/integration/test_discovery.py`,
`docs/jtbd-user-guide.md`.

**Algorithm.**

1. Index build: for every JTBD, create a document containing
   `id`, `title`, `actor.role`, `compliance`, `data_sensitivity`,
   `situation`, `motivation`, `outcome`, and `success_criteria`. Store the
   embedding from the configured `EmbeddingProvider` (U07) plus lexical tokens.
2. Vector index uses HNSW `M=16`, `efConstruction=200`, `efSearch=64`,
   cosine distance. Persist the index with the embedding model id; a model
   change rebuilds the index. This is the algorithm from the archived HNSW
   source.
3. Query endpoint `POST /discovery/jtbds` body
   `{"query": str, "filters": {"compliance": [], "data_sensitivity": [], "role": []}, "limit": 20}`.
   Apply filters first, then rank by cosine similarity, then break ties by
   `jtbd_id` lexicographically. Return `id`, `title`, `domain`, `score`, and
   the matched field names.
4. Lexical fallback when no embedding provider exists: BM25 over the same
   document fields with `k1=1.5`, `b=0.75`.
5. Tests: `filter_compliance`, `filter_sensitivity`, `semantic_ranking`,
   `lexical_fallback`, `tie_break_stable`, `model_change_rebuilds_index`.

### U38. Tokenised form portal URLs

**Goal.** Close architecture open question 3 with signed short-lived links.

**Files.** `python/flowforge-fastapi/src/flowforge_fastapi/portal.py` (new),
`python/flowforge-fastapi/src/flowforge_fastapi/router_runtime.py`,
`python/flowforge-core/src/flowforge/ports/signing.py`,
`python/flowforge-fastapi/tests/test_portal.py`,
`docs/workflow-ed-arch.md`.

**Algorithm.**

1. `PortalToken` Pydantic model: `instance_id`, `task_id`, `tenant_id`,
   `exp`, `scope: Literal["form"]`, `nonce`.
2. Token format is `base64url(json).base64url(hmac_sha256(secret, json))`
   using `hmac.compare_digest` for verification. Secret comes from
   `SigningPort`, never an env default. Default TTL is 900 seconds; maximum
   86400.
3. `GET /portal/tasks/{token}` verifies signature, expiry, and tenant scope;
   on success it renders only the form for that task, never the task inbox.
   On failure it returns 403 with detail `portal link invalid`.
4. One-time use is recorded in a revoked-nonce table with TTL 24 hours.
5. Tests: `valid_portal_link`, `expired_link`, `bad_signature`,
   `cross_tenant_link`, `nonce_replay_rejected`, `no_secret_in_payload`.

### U39. External i18n catalog storage

**Goal.** Close architecture open question 4 without changing generated defaults.

**Files.** `python/flowforge-core/src/flowforge/ports/catalog.py` (new),
`python/flowforge-fastapi/src/flowforge_fastapi/i18n_router.py` (new),
`python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/catalog_store.py` (new),
`python/flowforge-cli/src/flowforge_cli/jtbd/generators/i18n.py`,
`docs/workflow-ed-arch.md`.

**Algorithm.**

1. `CatalogPort` protocol: `async def get(self, tenant_id, lang, key) -> str | None`
   and `async def upsert(self, tenant_id, lang, key, value) -> None`.
2. Default implementation reads the generated catalog file; a host may wire
   a Postgres implementation with table
   `i18n_catalog (tenant_id, lang, key, value, updated_at)`.
3. Generator still emits the local catalog as the fallback. At runtime,
   `useT()` calls the FastAPI endpoint `GET /i18n/<lang>/<key>` first and
   falls back to the bundled catalog on 404.
4. Missing translations emit metric `flowforge_i18n_missing_total` with
   labels `lang` and `key`; no raw user text is logged.
5. Tests: `local_fallback`, `external_override`, `upsert_tenant_isolation`,
   `missing_metric`, `invalid_lang_rejected` (locale regex `^[a-z]{2}(-[A-Z]{2})?$`).

### U40. Signed definition bundle portability

**Goal.** Close architecture open question 5 with verifiable exported bundles.

**Files.** `python/flowforge-core/src/flowforge/dsl/bundle.py` (new),
`python/flowforge-cli/src/flowforge_cli/commands/bundle.py` (new),
`python/flowforge-fastapi/src/flowforge_fastapi/bundles_router.py` (new),
`tests/cross_runtime/fixtures/bundle_v1.json` (new),
`docs/workflow-framework-portability.md`.

**Algorithm.**

1. Bundle format v1: JSON with `schema_version`, `definitions: list[WorkflowDef]`,
   `checksums: dict[str,str]` (sha256 of canonical definition JSON), and
   `signature` (base64url of Ed25519 signature over the canonical bytes).
   Canonical JSON uses sorted keys, compact separators, and UTC ISO timestamps.
2. `build_bundle(definitions, signing_port) -> dict` computes checksums then
   signs. `verify_bundle(document, verify_port) -> list[WorkflowDef]` checks
   schema version, every checksum, then the signature; any failure raises
   `BundleInvalid` with the exact failing field.
3. CLI `flowforge bundle build --def <dir> --out <file>` and
   `flowforge bundle verify --file <file>`; no network required.
4. FastAPI `POST /bundles/import` verifies then stores definitions as
   drafts; `GET /bundles/<key>/export` builds a signed bundle.
5. Cross-runtime test: Python builds the bundle, TypeScript verifies it from
   `tests/cross_runtime/fixtures/bundle_v1.json`, and both compute the same
   checksum hash.
6. Tests: `bundle_round_trip`, `tampered_checksum`, `tampered_signature`,
   `wrong_schema_version`, `cross_runtime_checksum_parity`.


## 6. Verification matrix

After all units, the following must hold:

| Gate | Command | Expected |
|---|---|---|
| Full build | `bash scripts/check_all.sh` | 21/21 PASSED, 100% closed-package coverage |
| Audit | `make audit-2026` | exit 0, 14/14 signoff rows |
| Docs | `docs-qa` on every file in `docs/plans/scaffolded-capabilities/` and changed docs | 0 errors, 0 warnings |
| Stub scan | `rg -n 'NotImplementedError|TODO|FIXME|not implemented' python/*/src js/*/src` | only documented protocol declarations in `LlmProvider` remain |
| DSL status | `docs/workflow-dsl-reference.md` | no Rejected rows |
| Capability ledger | `docs/research/sota-parity/CAPABILITY_STATUS.md` | every row Implemented, or Blocked with a named external input |
| Site | `uv run python scripts/build_site.py --out site --base /flowforge/` | build succeeds; gallery images present |

## 7. Execution order

Units are ordered by dependency, not by difficulty. Do not start a later unit
before its predecessors are verified.

1. U01 to U06: DSL behaviour (no external inputs).
2. U07 to U12: protocols and adapters (U11 depends on U06 for outbox retry evidence).
3. U13, U14, U15: product feature depth.
4. U16 to U20: research, human and infrastructure items. Run these in parallel
   only when the named external inputs exist; otherwise record `BLOCKED_ON`.
5. U21 to U30: portability and tooling; U24 depends on U21 for version data,
   U30 depends on U24 for cross-runtime replay.
6. U31 to U40: editor and host-surface completion. U33 depends on U10,
   U34 depends on U40 for signed tags, U36 depends on the existing signing
   port, U37 depends on U07.
7. Final verification matrix, then update
   `docs/research/sota-parity/CAPABILITY_STATUS.md` and
   `docs/research/sota-parity/WORLD_CLASS_STATUS.md`.

## 8. Research decisions

| Decision | Chosen | Why | Source |
|---|---|---|---|
| Collaboration algorithm | Yjs CRDT with state-vector sync | Convergent concurrent edits, established editor practice | [Yjs](../../research/scaffolded-capabilities/sources/yjs-crdt.md) |
| Remaining-time model | Case-level split plus scikit-learn ElasticNet on `log1p` | PM4Py is AGPLv3 and cannot ship in an Apache-2.0 package; the same case-level split and ElasticNet baseline are implemented locally with BSD-licensed scikit-learn. See [PM4Py](../../research/scaffolded-capabilities/sources/pm4py.md) for the algorithmic precedent. | [PM4Py](../../research/scaffolded-capabilities/sources/pm4py.md) |
| Durable effects | Idempotency keys, outbox, compensation | Event history alone is not enough for external side effects | [Temporal](../../research/scaffolded-capabilities/sources/temporal-durable.md) |
| Tenant isolation | Postgres RLS with connection-local GUC; SQLite dev fallback | Database enforces isolation before user predicates | [PostgreSQL RLS](../../research/scaffolded-capabilities/sources/postgres-rls.md) |
| Accessibility validation | Automated axe plus human NVDA/VoiceOver pass | WCAG 2.2 conformance cannot be proven by rule checks alone | [WCAG 2.2](../../research/scaffolded-capabilities/sources/wcag-22.md) |
| UX measurement | Ten-item SUS with Lewis/Sauro grade bands | Standardised, comparable, small sample | [SUS](../../research/scaffolded-capabilities/sources/sus-scale.md) |
| MCP conformance | 2025-11-25 tools semantics, pagination, confirmation hook | Current stable specification at research date | [MCP](../../research/scaffolded-capabilities/sources/mcp-tools.md) |
| Native delivery | Expo EAS Build and Submit | Signed store binaries without local Xcode/Android SDK | [Expo](../../research/scaffolded-capabilities/sources/expo-submit.md) |
| GraphQL surface | Strawberry over FastAPI, no subscriptions in v1 | Async Python integration; queries and mutations are stateless over HTTP | [GraphQL](../../research/scaffolded-capabilities/sources/graphql-http.md) |
| BPMN depth | Map event subprocess, compensation, DMN, choreography to existing DSL | Keeps one execution engine; avoids a second runtime | [BPMN 2.0](../../research/scaffolded-capabilities/sources/bpmn-2.0.md) |
| Glossary interchange | SKOS RDF vocabulary | W3C standard for controlled vocabularies and collision-aware labels | [SKOS](../../research/scaffolded-capabilities/sources/skos.md) |
| Discovery index | HNSW with `M=16`, `efConstruction=200`, `efSearch=64` | Establish ANN algorithm with tunable recall and no external service | [HNSW](../../research/scaffolded-capabilities/sources/hnsw.md) |

Claims not backed by the archived rows above are marked `unverified` in the
inventory and must not be used as a release criterion without new research.
