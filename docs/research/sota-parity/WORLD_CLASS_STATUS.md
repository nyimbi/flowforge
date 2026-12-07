# World-class gap closure: final status (2026-12-07)

This is the canonical status for the gaps named in `docs/audit/ux-excellence.md`
and `docs/research/sota-parity/CAPABILITY_STATUS.md`. Every "Implemented" row
has code, tests and a passing gate. Rows marked "Blocked" require a human or
external infrastructure; no result is claimed for them.

| Gap | Status | Evidence / blocker |
| --- | --- | --- |
| No telemetry / SUS / heatmap validation | Instrumentation implemented; validation blocked | `python/flowforge-otel/src/flowforge_otel/telemetry.py` (consent filter, funnel, heatmap bins, SUS scoring), 16 tests. Real user data, consenting participants and session recordings require a research program. |
| No native mobile task app | Installable PWA implemented; store binaries blocked | `js/flowforge-mobile` (manifest, service worker, offline queue, accessible inbox), 10 tests. App Store / Play Store builds need platform SDKs, signing credentials and store accounts. |
| No process mining or custom KPI builder | Implemented | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/intelligence.py`, `intelligence_router.py`; `docs/process-intelligence.md`. |
| No predictive analytics | Implemented | Deterministic prefix-match remaining-time estimator and risk score in `intelligence.py`. |
| No full BPMN 2.0 | Broad core implemented | Python importer + JS parse/serialize/validate/fidelity; `docs/mobile-and-bpmn.md`, 245 designer tests. Vendor-specific extension elements are reported, not silently dropped. |
| Screen-reader pass unrun | Blocked (spec) | Automated prerequisites in `js/flowforge-ops-console/__tests__/screenreader.test.tsx`, axe clean. The sota-parity spec explicitly requires the human NVDA/VoiceOver row to stay unrun. |
| Process versioning / no deployment pipeline | Implemented | `docs/deployments.md`: gated pipeline, blue/green/canary, rollback, r11 table. |
| Kafka / SQS / OCR adapters | Implemented | Pre-existing Kafka/SQS triggers; new `OcrConnector`; `docs/integrations-p3.md`. |
| External IdP federation | Implemented (OIDC) | `flowforge_fastapi/federation.py`: discovery, JWKS, RS256 verification, roles mapping; local RSA-signed token tests. SAML is not included. |
| Agentic / MCP tool calling | Implemented | `flowforge_ai/mcp.py`: stdio JSON-RPC transport, schema-validated tool calls, provider specs; real subprocess test. |
| iPaaS marketplace / RPA | Implemented | `ConnectorRegistry` catalog and `RpaConnector` allow-listed action runner; `docs/integrations-p3.md`. |
| Managed SaaS | Blocked (infrastructure) | `docs/saas-deployment.md` ships Compose/K8s/Helm self-host path. Vendor-hosted control plane, billing and SLA require infrastructure and credentials outside this repo. |
| Blue / green / canary deployment | Implemented | `docs/deployments.md` plus `deploy/` manifests; deterministic 5/25/50/100 split. |

## Verification history

Each phase was merged only after `bash scripts/check_all.sh` (U24 gate) and
`make audit-2026` passed, with `docs-qa` clean on changed documentation:

- P1 `a7ca2f6`, P2 `e4fd1e2`, P3 `daa5685`, P4 `380f516`,
  P5 `40c8076`, P6 `45011c4`.
- Final gate: `check_all.sh` 21/21 PASSED, 59 packages, 5182 tests;
  `make audit-2026` exit 0, 14/14 signoff rows.
- Touched Python packages hold 100% branch coverage; JS packages typecheck
  and test clean (designer 245, mobile 10, ops-console 31).

## Open items requiring the user

1. Run a manual NVDA/VoiceOver pass and record it; the spec forbids claiming
   it without a human.
2. Recruit consenting users and collect SUS/funnel/heatmap data before
   claiming UX validation.
3. Provide platform SDKs/signing credentials for native store binaries.
4. Provide hosting, billing and on-call infrastructure for a managed SaaS.

## Scaffolded capability plan: implementation status (2026-12-07)

All 40 units in `docs/plans/scaffolded-capabilities/README.md` have been
implemented and verified. The DSL has no remaining Rejected kinds; gate
fields and effect retry are load-bearing. Protocol gaps are closed by the
embedding provider, OCR extras, Playwright driver, connector enablement API,
OTel telemetry wiring and the full MCP client surface. Product depth now
includes SAML, a trained remaining-time model, advanced BPMN mappings,
consented SUS instrumentation, a native client source tree and a tenant
operator. Portability adds the TypeScript engine, cross-bundle inheritance,
generated TODO ratchet, SQLite tenant scoping, GraphQL adapter and canonical
event log. Editor surfaces add drag reorder, SKOS glossary, connector panel,
versioning, reports/alerts, key management, discovery, portal links, external
i18n catalogs and signed bundles.

### External blockers (no result claimed)

- `BLOCKED_ON` human: the manual NVDA/VoiceOver pass. The signed checklist
  is `docs/audit-2026/screen-reader-checklist.md`; its rows are still pending.
- `BLOCKED_ON` participants: a consented SUS/funnel/heatmap study. The
  instrument and protocol exist at `docs/research/ux-study/README.md`.
- `BLOCKED_ON` credentials: signed App Store and Play Store binaries. The
  Expo source and EAS configuration are in `js/flowforge-mobile-native/`.
- `BLOCKED_ON` infrastructure: a vendor-hosted SaaS tenant. The CRD,
  reconciler and Helm values are in `deploy/operator/` and
  `deploy/helm/flowforge/values.saas.yaml`.

### Final verification

- `bash scripts/check_all.sh`: U24 gate PASSED, 61 packages, 5333 tests.
- `make audit-2026`: exit 0, 14/14 signoff rows.
- Touched Python packages: 100% branch coverage.
- JS packages: all test and typecheck gates clean.
- `docs-qa`: 0 errors, 0 warnings on all changed documentation.
