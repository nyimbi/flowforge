# SOTA capability implementation status

`docs/sota-research.md` is a June 2026 competitive snapshot, not a committed checklist. This file records what is actually implemented now, with repository evidence.

| Capability from the research matrix | Status | Evidence |
| --- | --- | --- |
| State machine, fork/join, saga, outbox, rollback, concurrent fire | Implemented | `python/flowforge-core/src/flowforge/engine/` |
| Cron/interval/once triggers and sweeps | Implemented | `python/flowforge-scheduler/` |
| AI/LLM workflow step, governance, review, replay | Implemented | `python/flowforge-ai/`, M7 specs |
| AI-assisted process design | Implemented | `js/flowforge-designer/src/aiPanel.tsx` (`AiDraftPanel`), designer AI router |
| Human task inbox, assignment, delegation, SLA escalation | Implemented | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/task_inbox.py`, `python/flowforge-fastapi/src/flowforge_fastapi/tasks_router.py` |
| Real-time process monitoring dashboard | Implemented | FastAPI dashboard + `@flowforge/ops-console` + workspace SSE/resync |
| Immutable tamper-evident audit | Implemented | `python/flowforge-audit-pg/`, audit ratchets |
| RBAC/ABAC, RLS, signed audit, multi-tenancy | Implemented | ports + adapters; `make audit-2026-conformance-p0` |
| Tracing, metrics, replay, conformance suite | Implemented | flowforge-otel/otel packages, replay simulator, conformance tests |
| CLI + code generation + cross-runtime parity + deterministic regen | Implemented | `python/flowforge-cli/`, `scripts/check_all.sh` |
| Product telemetry, funnels, heatmaps, SUS instrumentation | Implemented (instrumentation) | `python/flowforge-otel/src/flowforge_otel/telemetry.py`: consent-gated, allow-listed properties, salted session hashes, SUS scoring; real-user validation remains research-deferred |
| Sub-workflows, child isolation, close policies | Implemented | M3 specs + `test_subworkflow_links.py` |
| Process versioning/deployment lifecycle | Implemented | versions pinned at spawn; `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/deployments.py`, `python/flowforge-fastapi/src/flowforge_fastapi/deployments_router.py`, r11 migration; see `docs/deployments.md` |
| Blue/green and canary deployment | Implemented | deterministic bucketed traffic split, gated pipeline, pause/resume/rollback; `docs/deployments.md` |
| BPMN 2.0 compliance | Implemented (broad core) | Python importer + JS parser/serializer/validator/fidelity; `docs/mobile-and-bpmn.md`; unknown extension elements reported |
| Mobile-ready task UI | Implemented (installable PWA) | `js/flowforge-mobile`: offline queue, service worker, manifest, accessible inbox; native store binaries need platform SDKs/signing (external) |
| Webhook/event-bus triggers, connectors, document processing | Implemented | Kafka/SQS triggers in `python/flowforge-connectors/`, OCR in `ocr.py`; see `docs/integrations-p3.md` |
| SSO/OAuth2/SAML federation | Implemented (OIDC) | `python/flowforge-fastapi/src/flowforge_fastapi/federation.py`: discovery, JWKS, RS256 verification; SAML not included |
| Agentic/MCP tool calling, iPaaS marketplace, RPA | Implemented | `python/flowforge-ai/src/flowforge_ai/mcp.py`, `flowforge_connectors/registry.py`, `flowforge_connectors/rpa.py`; see `docs/integrations-p3.md` |
| Process mining, custom KPI/report builder, predictive analytics | Implemented | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/intelligence.py`, `python/flowforge-fastapi/src/flowforge_fastapi/intelligence_router.py`; see `docs/process-intelligence.md` |
| Blue/green/canary deployment | Implemented | `docs/deployments.md` rollout controller + `deploy/` manifests |
| Managed SaaS | Not implemented (externally blocked) | self-hostable Docker Compose/Kubernetes/Helm path in `docs/saas-deployment.md`; vendor-hosted control plane, billing and SLA require infrastructure and credentials outside this repo |

Conclusion: **not every capability** from the competitive research is implemented. The sota-parity plan deliberately scoped a portable framework plus AI/task/dashboard parity; those named units are complete. The remaining rows are product-strategy decisions, not unfinished work items in the plan.
