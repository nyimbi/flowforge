# Flowforge

Flowforge is a portable workflow framework for building regulated,
multi-tenant business applications from a declarative workflow DSL and
jobs-to-be-done (JTBD) bundles. The core is pure Python with no I/O
dependencies; hosts wire infrastructure through explicit ports.

**Public documentation:** [nyimbi.github.io/flowforge](https://nyimbi.github.io/flowforge/).

## Why this project exists

Business workflows tend to rot into scattered service code. The rules that
decide who approves a claim, when an SLA breaches, and what gets audited end
up spread across controllers, cron jobs, and queue consumers. That makes a
simple question, "why did this case end up here?", surprisingly hard to
answer, and it makes changing the process risky.

Existing workflow platforms force a trade-off. Developer-first engines give
you durable execution but leave the product surface (forms, task inbox,
operator console, audit evidence) to be rebuilt every time. Low-code suites
give you screens but tie your process to a vendor runtime and a proprietary
model. Regulated teams need both: deterministic, replayable execution and a
host application they can actually own.

Flowforge is the bet that those two things can be separated cleanly:

- **Declarative over implicit.** A workflow is one JSON document. A compiler
  validates its topology before any instance runs, so unreachable states,
  duplicate transition priorities, and dead ends fail early.
- **I/O-free core, host-wired edges.** The engine never imports a database,
  HTTP client, or message bus. Fifteen ports define the boundary. Postgres,
  FastAPI, Kafka, OIDC, and everything else are adapters a host chooses.
- **Deterministic by default.** Guards use a frozen operator registry, never
  `eval`. Two-phase fire separates "choose a transition" from "commit effects".
  The simulator, replay tool, and cross-runtime fixtures prove the same
  definition behaves the same way in Python and TypeScript.
- **Generated, not copy-pasted.** A JTBD bundle describes the job once;
  the generator emits backend, frontend, workflow, form, test, i18n, and
  operator-manual artifacts. Regeneration is byte-identical, so drift is a
  CI failure rather than a surprise during an incident.
- **Portable by construction.** Flowforge was extracted from UMS, but a UMS
  checkout is not a runtime dependency. Nothing in this repository imports
  UMS for ordinary package development.

The result is a framework you can embed in your own application and still
take through a hostile security review: hash-chained audit, tenant isolation,
no default signing secret, no string-interpolated SQL, and ratchets that
fail the build if those invariants regress.

## What you can do with it

### Describe a job, then generate the application

Write a JTBD bundle (JSON or YAML) describing actors, situation, motivation,
outcome, data capture, documents, approvals, SLAs, notifications, and
compliance. `flowforge jtbd-generate` turns it into a working host surface:

```bash
uv run flowforge jtbd-generate \
  --jtbd examples/insurance_claim/jtbd-bundle.json \
  --out /tmp/flowforge-insurance \
  --force
```

The generated tree includes workflow definitions, form specs, SQLAlchemy
models, FastAPI routers, React steps, Playwright e2e tests, design tokens,
i18n catalogs, and an operational restore runbook.

### Model and simulate workflows visually

Use the React designer to draw states, transitions, gates, escalations, and
swimlanes, or edit `definition.json` directly. Validate and simulate before
shipping:

```bash
uv run flowforge validate --def /tmp/flowforge-insurance/workflows/claim_intake/definition.json
uv run flowforge simulate --def /tmp/flowforge-insurance/workflows/claim_intake/definition.json --events submit
uv run flowforge replay --def <definition> --events-file <event-log>
```

The designer supports keyboard editing, position persistence, clickable
validation errors, diff review, and BPMN 2.0 import/export with structural
validation. See the
[workflow editor capability spec](docs/workflow-ed.md) and
[BPMN support notes](docs/mobile-and-bpmn.md).

### Run durable, multi-tenant execution

The two-phase engine evaluates guards and picks one transition, then commits
effects, saga steps, outbox envelopes, audit records, and snapshots as a unit.
A phase-2 failure restores the pre-fire snapshot; concurrent fires on one
instance are rejected. Available primitives include parallel fork/join with
per-token dispatch, sub-workflows with child isolation and close policies,
timers and cron/interval/once schedules, business-calendar-aware SLAs and
escalation, and human tasks with assignment, delegation, and form validation.

### Operate the process after launch

- A FastAPI ops dashboard and `@flowforge/ops-console` show overview counts,
  instances, human tasks, audit events, health, and stuck instances.
- The human task inbox supports keyset pagination, RBAC-capped candidates,
  delegation, and completion validation.
- Process mining discovers variants and directly-follows graphs from the
  event log; a whitelisted KPI builder queries the rollup table; deterministic
  predictors estimate remaining time and risk. See
  [process intelligence](docs/process-intelligence.md).
- Definition deployments use a gated pipeline with blue/green or canary
  traffic splitting, pause/resume, and rollback. See
  [deployments](docs/deployments.md).

### Extend it with your own infrastructure

Adapters already cover FastAPI, SQLAlchemy/Postgres with RLS, tenancy, static
or SpiceDB RBAC, hash-chained audit, outbox, S3 documents, money, signing,
multichannel notifications, OTel tracing, and metrics. The integration surface
also includes Kafka and SQS triggers, OCR extraction, an iPaaS connector
catalog, scripted RPA, OIDC federation with RS256 verification, and MCP tool
calling for agents. See [integration capabilities](docs/integrations-p3.md).

### Take it mobile and deploy it

`js/flowforge-mobile` is an installable task app with an offline action
queue and a service worker. The deployment kit provides Docker Compose,
Kubernetes manifests, and a Helm chart for self-hosting. See
[mobile and BPMN](docs/mobile-and-bpmn.md) and
[SaaS deployment](docs/saas-deployment.md).

A consolidated status of every capability, including the few items that
need human research or external infrastructure, lives in
[world-class status](docs/research/sota-parity/WORLD_CLASS_STATUS.md).

## Start here

From a fresh source checkout:

```bash
make setup
```

That runs [scripts/setup.sh](scripts/setup.sh), which verifies `uv`, Python,
Node, and `pnpm`, installs the Python and JS workspaces plus the
visual-regression harness, and smoke-checks the CLI.

Prerequisites:

- Python 3.11+
- `uv`
- Node 22 for the CI-compatible JS path
- `pnpm` 11.1.3 for the repo's `allowBuilds` semantics

If you only need the CLI:

```bash
uv sync
uv run flowforge --help
uv run flowforge tutorial --out /tmp/flowforge-demo --no-pause
```

Run the normal local gate with:

```bash
bash scripts/check_all.sh
```

`make audit-2026-release-local` adds the fail-closed release checks.
External release certification stays separate because it needs browser
execution, retained evidence, optional LLM sidecars, downstream parity, and
live Postgres. See the
[external release runbook](docs/audit-2026/external-release-runbook.md).

## Recent capability additions

The 2026-12 world-class pass added the following, each with real tests and
green gates:

- Gated deployment lifecycle with deterministic blue/green and canary
  rollout (`r11_deployments`).
- Process mining, custom KPIs, and predictive estimates
  (`docs/process-intelligence.md`).
- OCR, iPaaS catalog, RPA, OIDC federation, and MCP tool calling
  (`docs/integrations-p3.md`).
- Installable mobile task PWA and broad BPMN 2.0 modeller support
  (`docs/mobile-and-bpmn.md`).
- Privacy-safe telemetry, funnel, heatmap, and SUS instrumentation with
  automated screen-reader prerequisites (`docs/audit/ux-excellence.md`).
- Self-hostable Compose, Kubernetes, and Helm deployment assets plus an
  `r12_instances_active_index` partial index for large-instance counts.

Package metadata may still report `0.5.0` until the formal release bump;
the documentation uses `v0.6.0` for the post-hardening state.

## Version history

| Version | Date | Highlights |
|---|---|---|
| **0.6.0 (unreleased hardening)** | 2026-12-07 | Deployment rollouts, process intelligence, OCR/RPA/OIDC/MCP, mobile PWA, broad BPMN, telemetry instrumentation |
| **0.5.x (hardening)** | 2026-07-08 | Security hardening (S-01/S-02/S-03), UI/UX and CLI passes, adapter completion, audit tests |
| **v0.5.0** | 2026-06-07 | FaultInjector (7 modes), WorkflowDiffer, `tutorial --domain`, 30 domain bundles |
| v0.4.0 | 2026-06-06 | AI draft/quality/compliance CLI, JobMap component, pre-commit hook and GH Action |
| v0.3.0 | 2026-06-04 | `forks_enabled` default-on, `jtbd lint/lock/fork` CLI, E1 linter core |
| v0.2.0 | 2026-06-01 | Parallel fork engine, JWT/RBAC, Instance.tokens, per-fix metrics, registries |
| v0.1.0 | 2026-05-08 | audit-2026 hardening: 77 findings closed, SECURITY-BREAKING HMAC removal |

> **v0.3.0+**: `FLOWFORGE_FORKS_ENABLED` is on by default. Set `=0` to disable
> parallel fork dispatch.
> **v0.1.0 SECURITY-BREAKING**: HMAC default secrets were removed. Read
> [SECURITY-NOTE.md](docs/audit-2026/SECURITY-NOTE.md) and run
> `flowforge pre-upgrade-check` before upgrading an existing host.

---

## Technical reference

## Three authoring levels

1. **JTBD bundle**: a product/workflow author describes the job, actors, data,
   documents, approvals, SLAs, notifications, compliance, and design tokens.
2. **Generator output**: `flowforge jtbd-generate` emits application code,
   workflow definitions, form specs, tests, docs, i18n, and design tokens.
3. **Workflow DSL**: the visual designer or code author edits the generated
   `definition.json` directly when a workflow needs more precision than the
   bundle synthesis provides.

For one JTBD such as `claim_intake`, the generator emits a host app surface
that typically includes:

| Output | Purpose |
|---|---|
| `workflows/<id>/definition.json` | Flowforge workflow DSL |
| `workflows/<id>/form_spec.json` | Form renderer schema |
| `workflows/<id>/diagram.mmd` | Mermaid source diagram |
| `workflows/<id>/reachability.json` or `reachability_skipped.txt` | Optional reachability proof |
| `backend/src/<pkg>/models.py` | SQLAlchemy model |
| `backend/src/<pkg>/services/<id>_service.py` | Domain service |
| `backend/src/<pkg>/routers/<id>_router.py` | FastAPI route surface |
| `backend/src/<pkg>/adapters/<id>_adapter.py` | EntityAdapter and fire wrapper |
| `backend/tests/<id>/test_simulation.py` | Simulator tests |
| `backend/tests/<id>/test_property.py` | Property tests |
| `frontend/src/.../Step.tsx` | React workflow step |
| `frontend/src/.../runtimeClient.ts` | Runtime API client |
| `frontend/src/.../design_tokens.css` | Host skin/theme tokens |
| `frontend-admin/...` | Admin shell and matching theme tokens |
| `tests/e2e/<id>.spec.ts` | Playwright happy path |
| `docs/ops/<bundle>/restore-runbook.md` | Generated operational runbook |

The generator is deterministic. Given the same bundle and sidecars, it emits
the same bytes. CI diffs committed example output against fresh regeneration.

## JTBD bundle grammar

A JTBD bundle is JSON or YAML. The canonical models live in
[spec.py](python/flowforge-jtbd/src/flowforge_jtbd/dsl/spec.py), and the CLI
validates bundles against the bundled `jtbd-1.0` JSON schema.

Top-level shape:

```yaml
project:
  name: insurance-claim-demo
  package: insurance_claim_demo
  domain: claims
  tenancy: single
  languages: [en, fr-CA]
  currencies: [USD, ZAR]
  frontend_framework: nextjs
  frontend:
    form_renderer: real
  design:
    primary: "#0f766e"
    accent: "#f59e0b"
    font_family: '"IBM Plex Sans", system-ui, sans-serif'
    density: compact
    radius_scale: 1.5
shared:
  roles: [adjuster, supervisor, claimant]
  permissions: [claim_intake.read]
jtbds:
  - id: claim_intake
    title: File an insurance claim
    actor:
      role: claimant
      external: true
    situation: A policyholder suffers a covered loss.
    motivation: Recover insured losses quickly.
    outcome: Claim is accepted into triage.
    success_criteria:
      - Claim ID is generated within 5 minutes.
    data_capture:
      - id: claimant_name
        kind: text
        label: Claimant full name
        required: true
        pii: true
    documents_required:
      - kind: proof_of_loss
        min: 1
        freshness_days: 90
        av_required: true
    edge_cases:
      - id: large_loss
        condition: loss_amount > 100000
        handle: branch
        branch_to: senior_triage
    approvals:
      - role: adjuster
        policy: 1_of_1
    sla:
      warn_pct: 80
      breach_seconds: 86400
    notifications:
      - trigger: state_enter
        channel: email
        audience: claimant
    metrics:
      - claim_intake.submission_count
    compliance: [SOC2]
    data_sensitivity: [PII]
```

### Top-level fields

| Field | Required | Meaning |
|---|---:|---|
| `project` | yes | Bundle metadata and host-app defaults |
| `shared` | no | Shared roles, permissions, and entity metadata |
| `jtbds` | yes | One or more JTBD specs; IDs must be unique |

### `project`

| Field | Required | Allowed values / notes |
|---|---:|---|
| `name` | yes | Human-readable project name |
| `package` | yes | ASCII snake_case identifier |
| `domain` | yes | Host domain label |
| `tenancy` | no | `none`, `single`, `multi`; default `single` |
| `languages` | no | Locale tags used for generated i18n catalogs |
| `currencies` | no | Currency codes used by forms/money fields |
| `frontend_framework` | no | `nextjs`, `remix`, `vite-react`; default `nextjs` |
| `frontend.form_renderer` | no | `skeleton` or `real`; default `skeleton` |
| `design.primary` | no | CSS hex `#RGB`, `#RRGGBB`, or `#RRGGBBAA` |
| `design.accent` | no | CSS hex |
| `design.font_family` | no | CSS font-family string |
| `design.density` | no | `compact` or `comfortable` |
| `design.radius_scale` | no | Number from `0.0` to `4.0` |
| `compliance` | no | Project-wide compliance regimes |
| `data_sensitivity` | no | Project-wide sensitivity labels |

### `jtbds[]`

| Field | Required | Meaning |
|---|---:|---|
| `id` | yes | ASCII snake_case JTBD ID |
| `title` | no | Human title |
| `version` | no | Strict `MAJOR.MINOR.PATCH`; default `1.0.0` |
| `status` | no | `draft`, `in_review`, `published`, `deprecated`, `archived` |
| `actor` | yes | `role`, optional `department`, optional `external` |
| `situation` | yes | Context that triggers the job |
| `motivation` | yes | Why the actor wants the job done |
| `outcome` | yes | Desired end state |
| `success_criteria` | yes | At least one measurable criterion |
| `data_capture` | no | Fields captured by forms and models |
| `documents_required` | no | Required supporting documents |
| `edge_cases` | no | Known branches/reject/escalate/compensate paths |
| `approvals` | no | Approval lanes and policies |
| `sla` | no | Warning percentage and breach budget |
| `notifications` | no | Notification rules |
| `metrics` | no | Metric names emitted/generated for the workflow |
| `requires` | no | IDs or capabilities this JTBD depends on |
| `compliance` | no | JTBD-level compliance regimes |
| `data_sensitivity` | no | JTBD-level sensitivity labels |

### Enums and validation rules

`data_capture[].kind`:

```text
text, number, money, date, datetime, enum, boolean, party_ref, document_ref,
email, phone, address, textarea, signature, file
```

The current `jtbd-1.0` JSON schema requires every `data_capture` field to
declare `pii` explicitly as `true` or `false`. The parser also produces
focused errors for these sensitive field kinds:

```text
email, phone, party_ref, signature, file, address, text, textarea
```

`edge_cases[].handle`:

```text
branch, reject, escalate, compensate, loop
```

If `handle` is `branch`, `branch_to` is required.

`approvals[].policy`:

```text
1_of_1, 2_of_2, n_of_m, authority_tier
```

If `policy` is `n_of_m`, `n` is required. If `policy` is `authority_tier`,
`tier` is required.

`notifications[].trigger`:

```text
state_enter, state_exit, sla_warn, sla_breach, approved, rejected, escalated
```

Those are the standard engine-trigger names. Domain bundles may also use
custom event names for domain-specific alerts.

`notifications[].channel`:

```text
email, sms, slack, webhook, in_app, mail, push
```

`compliance`:

```text
GDPR, SOX, HIPAA, PCI-DSS, ISO27001, SOC2, NIST-800-53, CCPA
```

`data_sensitivity`:

```text
PII, PHI, PCI, secrets, regulated
```

Identifier fields such as `project.package` and `jtbds[].id` must start with
an ASCII lowercase letter and then contain only ASCII lowercase letters,
digits, and U+005F.

## Generate applications

Use the generator directly when you already have a bundle:

```bash
uv run flowforge jtbd-generate \
  --jtbd path/to/jtbd-bundle.json \
  --out ./generated \
  --force
```

Use the project scaffolder when you want a new host project skeleton:

```bash
uv run flowforge new my-claims-app \
  --jtbd examples/insurance_claim/jtbd-bundle.json \
  --out /tmp
```

Add or refresh a JTBD inside an existing generated project:

```bash
uv run flowforge add-jtbd path/to/jtbd-bundle.json --project ./my-claims-app
```

Lint a bundle before generation:

```bash
uv run flowforge jtbd lint --bundle path/to/jtbd-bundle.json --warn-only
```

Authoring loop:

1. Edit `jtbd-bundle.json`.
2. Run `uv run flowforge jtbd lint --bundle jtbd-bundle.json --warn-only`
   while drafting. Remove `--warn-only` for release-quality lifecycle lint.
3. Run `uv run flowforge jtbd-generate --jtbd jtbd-bundle.json --out generated --force`.
4. Run generated tests and inspect generated diffs.
5. Edit `workflows/<id>/definition.json` in the visual designer when the
   synthesized workflow needs manual topology changes.

## Workflow DSL

A workflow definition is one JSON document with a canonical schema. The
compiler validates topology before execution: unreachable states, duplicate
transition priorities, dead ends, invalid sub-workflow references, and
related shape errors fail before runtime.

Minimal shape:

```json
{
  "key": "claim_intake",
  "version": "0.1.0",
  "subject_kind": "claim",
  "initial_state": "intake",
  "states": [
    { "name": "intake", "kind": "manual_review", "swimlane": "claimant" },
    { "name": "review", "kind": "manual_review", "swimlane": "adjuster" },
    { "name": "done", "kind": "terminal_success" }
  ],
  "transitions": [
    {
      "id": "submit",
      "event": "submit",
      "from_state": "intake",
      "to_state": "review",
      "priority": 0,
      "guards": [],
      "gates": [],
      "effects": []
    }
  ]
}
```

Validate and simulate it:

```bash
uv run flowforge validate --def workflows/claim_intake/definition.json
uv run flowforge simulate --def workflows/claim_intake/definition.json --events submit
```

The full reference covers every state kind, gate, effect, the execution
policy, and escalations, with each kind's status. Some kinds (the `hibernate`
state, the `hibernate` effect, and the `co_signature`, `compliance`, and
`custom_webhook` gates) are accepted by the schema but rejected by the
validator. See [workflow DSL reference](docs/workflow-dsl-reference.md).

## Visual workflow editor

The visual workflow editor lives in [js/flowforge-designer](js/flowforge-designer).
It is a React package around ReactFlow plus Flowforge-specific panels:

- node palette with draggable `state`, `transition`, `task`, and `gate` types;
- canvas for states and transitions;
- position persistence for layout-stable workflow diagrams;
- property panel for state, transition, gate, escalation, delegation,
  document, and checklist fields;
- form builder, validation panel with clickable errors, simulation panel,
  diff viewer, and review/comment helpers.

Keyboard shortcuts cover delete, undo/redo, select all, fit/expand, and
escape flows (`Delete`, `Ctrl+Z`, `Ctrl+Y`, `Ctrl+A`, `E`, `Escape`). Empty
canvases render an authoring state instead of a blank surface.

Embed it in a host admin application:

```tsx
import { Designer, sampleWorkflow } from "@flowforge/designer";

export function WorkflowEditorPage() {
  return (
    <main style={{ height: "100vh" }}>
      <Designer workflow={sampleWorkflow()} />
    </main>
  );
}
```

Generated host applications are skinnable through `project.design`. A single
bundle-level token block drives CSS variables, Tailwind theme config,
TypeScript theme exports, customer-facing frontend styling, and admin-console
styling. Hosts should wrap `@flowforge/designer` in their own app shell and
map host design tokens to Flowforge CSS variables. The editor remains a
tenant-admin tool: dense controls, predictable layout, clear status, no
decorative chrome.

Designer verification:

```bash
pnpm --dir js --filter @flowforge/designer test
pnpm --dir js --filter @flowforge/designer build
pnpm --dir tests/visual_regression test
```

## Runtime architecture

Flowforge core is I/O-free. The host application wires ports at startup and
can swap adapters without changing workflow definitions.

The engine is two-phase:

1. Evaluate guards and choose one transition.
2. Commit effects, saga steps, outbox envelopes, audit records, and snapshots.

If audit or outbox dispatch fails, the engine restores the pre-fire snapshot.
Per-instance fire is serialized; concurrent fires for one instance raise
`ConcurrentFireRejected`.

The expression evaluator is a frozen operator registry. There is no `eval`,
no arbitrary Python execution, and Python/TypeScript parity is tested on
every PR. Runtime guard evaluation and validator paths use `strict_ops=True`;
a single-key dict whose key is neither `var` nor a registered operator raises
`EvaluationError` (wrapped as `GuardEvaluationError` in runtime guard
evaluation) instead of returning a truthy literal.

### The 15 ports

| # | Port | Purpose | Typical implementation |
|---|---|---|---|
| 1 | `TenancyResolver` | Resolve tenant and bind session scope | `flowforge-tenancy` |
| 2 | `RbacResolver` | Permission checks and seed registration | static or SpiceDB |
| 3 | `AuditSink` | Hash-chain audit recording and verification | `flowforge-audit-pg` |
| 4 | `OutboxRegistry` | Register and dispatch outbox envelopes | `flowforge-outbox-pg` |
| 5 | `DocumentPort` | Document attachment and classification | S3/document adapter |
| 6 | `MoneyPort` | Money formatting and conversion | `flowforge-money` |
| 7 | `SettingsPort` | Host settings | host supplied |
| 8 | `SigningPort` | Sign and verify payloads | KMS or explicit dev HMAC |
| 9 | `NotificationPort` | Render and send notifications | multichannel adapter |
| 10 | `RlsBinder` | Bind Postgres RLS context | `flowforge-sqlalchemy` |
| 11 | `EntityAdapter` | Domain create/update/lookup/compensate | generated or host supplied |
| 12 | `MetricsPort` | Emit metrics | host supplied or OTel |
| 13 | `TaskTrackerPort` | Create operational tasks | host supplied |
| 14 | `AccessGrantPort` | Temporary access grants | host supplied |
| 15 | `TracingPort` | Span and event tracing | `flowforge-otel` or noop |

Tests use in-memory fakes through `flowforge.testing.port_fakes`.

## Repository layout

```text
flowforge/
  python/                         uv workspace packages
    flowforge-core/                DSL, compiler, engine, simulator, ports
    flowforge-fastapi/             HTTP/WS adapter plus ops and intelligence APIs
    flowforge-sqlalchemy/          durable Postgres storage, RLS, rollouts
    flowforge-scheduler/           schedules, timers, SLA escalation
    flowforge-ai/                  AI steps, draft assist, MCP tools
    flowforge-connectors/          Kafka, SQS, OCR, RPA, connector catalog
    flowforge-otel/                tracing, metrics, product telemetry
    flowforge-cli/                 Typer CLI
    flowforge-jtbd/                canonical JTBD models/schema
    flowforge-jtbd-hub/            registry/hub surface
    flowforge-jtbd-*/              domain JTBD libraries
  js/
    flowforge-types/               TypeScript workflow/form types
    flowforge-renderer/            form renderer and TS expression evaluator
    flowforge-runtime-client/      REST/WS runtime client
    flowforge-step-adapters/       reusable generated-step adapters
    flowforge-designer/            visual workflow editor and BPMN support
    flowforge-jtbd-editor/         JTBD authoring editor
    flowforge-ops-console/         React operations console
    flowforge-mobile/              installable offline task app
    flowforge-integration-tests/   cross-runtime JS tests
  deploy/
    docker/                       Compose and Dockerfile
    k8s/                          Kubernetes manifests
    helm/flowforge/               Helm chart
  examples/
    insurance_claim/
    hiring-pipeline/
    building-permit/
  tests/
    audit_2026/
    conformance/
    property/
    chaos/
    cross_runtime/
    edge_cases/
    observability/
    integration/
    visual_regression/
  docs/
  scripts/
```

The monorepo has 49 Python workspace members and 10 JS workspace members.
Fifteen Python packages are strategic shipping packages; the 30
`flowforge-jtbd-*` domain libraries remain source/workspace members until
each passes the rebrand or content-review gate.

## Development commands

Common loops:

```bash
uv run pytest python/flowforge-core/tests -q
uv run pytest tests/audit_2026 -q --tb=short
uv run pytest tests/conformance -m invariant_p0
uv run pyright python/flowforge-core/src --pythonversion 3.11

pnpm --dir js -r test
pnpm --dir js --filter @flowforge/designer test
pnpm --dir js --filter @flowforge-renderer test
```

Full local gate, which is the CI source of truth:

```bash
bash scripts/check_all.sh
```

Local and external release gates:

```bash
make audit-2026-release-local
make audit-2026-release-external-preflight
make audit-2026-release-external
```

The external gate requires a browser-capable environment, `BACKEND_ROOT` for
downstream UMS parity when that proof is being collected, a live
`FLOWFORGE_TEST_PG_URL`, and reviewed sidecar evidence.

## CLI surface

Run `uv run flowforge --help` for the live command list.

| Command | Purpose |
|---|---|
| `flowforge tutorial [--domain <name>]` | Interactive walkthrough; `--domain` loads any installed domain bundle |
| `flowforge new` | Scaffold a host project from a JTBD bundle |
| `flowforge add-jtbd` | Add or refresh one JTBD in a generated project |
| `flowforge jtbd-generate` | Deterministically generate app artifacts |
| `flowforge jtbd lint [--strict]` | Lint bundle for lifecycle, dependency, actor-consistency issues |
| `flowforge jtbd lock --init\|--verify` | Generate or verify a deterministic bundle lockfile |
| `flowforge jtbd fork <upstream> --tenant <id>` | Fork a bundle with tenant provenance tracking |
| `flowforge jtbd ai-draft "<desc>"` | Draft a JTBD from natural language (requires `ANTHROPIC_API_KEY`) |
| `flowforge jtbd quality-score` | 0-100 rubric quality score per JTBD |
| `flowforge jtbd compliance-lint` | 8-regime compliance linter |
| `flowforge status [--json]` | Rich workspace status report |
| `flowforge lint-jtbd` | Top-level JTBD lint command |
| `flowforge new-workflow` | Scaffold a minimal `workflow_def.json` |
| `flowforge validate` | Validate workflow definitions |
| `flowforge simulate [--fault mode:state]` | Simulate events with injectable failures |
| `flowforge replay` | Replay workflow events |
| `flowforge diff` | Diff workflow/JTBD structures |
| `flowforge version` | Print installed CLI and Python versions |
| `flowforge doctor` | Check runtime, packages, and environment with fix hints |
| `flowforge completion --shell bash\|zsh\|fish` | Print shell completion setup |
| `flowforge pre-upgrade-check` | Check host upgrade readiness |
| `flowforge generate-llmtxt` | Generate an agent quickstart |
| `flowforge audit verify` | Verify audit-chain evidence |
| `flowforge audit-2026 health` | Query release-health probes |

## CI and release gates

Pull requests run:

- `flowforge-gate.yml`: wraps `scripts/check_all.sh`.
- `audit-2026.yml`: matrix over unit, conformance, property, cross-runtime,
  edge, e2e, ratchets, and signoff checks.
- `audit-2026-dom-baselines.yml`: reviewable DOM baseline artifacts.
- `audit-2026-browser-e2e.yml`: browser full-stack generated workflow.
- `jtbd-lint.yml`: advisory or strict JTBD linting, depending on
  `JTBD_LINT_STRICT`.

Manual release certification uses `audit-2026-release-external.yml`.

## Security

Hardening closes the S-class items:

- **S-01 dashboard XSS**: HTML routes render database and query values
  through `_h()`, which wraps `html.escape(..., quote=True)`.
- **S-02 evaluator guard bypass**: strict operator mode is enforced for
  runtime and validator guard evaluation, so unknown operators raise instead
  of evaluating as truthy dictionaries.
- **S-03 pgvector SQL identifiers**: table, schema, and index identifiers
  pass through a regex allowlist before interpolation into SQL.

Related client/server hardening:

- `DocumentReviewStep` sanitizes document links and permits only `http:` and
  `https:` URLs; `javascript:` and `data:` fall back to `#`.
- HMAC verification paths use timing-safe `hmac.compare_digest`.

Non-negotiable safety gates:

- No default HMAC signing secret.
- No string-interpolated SQL.
- No `==` comparison for HMAC digests.
- No silent `except Exception: pass`.
- Conformance tests enforce tenant isolation, two-phase atomicity, replay
  determinism, snapshot isolation, cross-runtime expression parity, RBAC seed
  integrity, audit-chain monotonicity, migration/RLS safety, and parallel-fork
  token primitives.
- Security-impacting changes must be documented in
  [SECURITY-NOTE.md](docs/audit-2026/SECURITY-NOTE.md).

## Examples

| Example | Demonstrates |
|---|---|
| [examples/insurance_claim](examples/insurance_claim) | Claim intake, triage, adjudication, payout, documents, signing, audit |
| [examples/hiring-pipeline](examples/hiring-pipeline) | Candidate sourcing, screening, interviews, offer workflow |
| [examples/building-permit](examples/building-permit) | Permit intake, plan review, inspections, issuance, tenant data |

## Documentation

- [public documentation site](docs/github-pages.md): what is published and how it deploys.
- [flowforge handbook](docs/flowforge-handbook.md): comprehensive system handbook.
- [JTBD user guide](docs/jtbd-user-guide.md): write, manage, generate, review,
  and edit JTBD-driven applications.
- [JTBD generation](docs/jtbd-generation.md): generator behavior and host integration.
- [workflow framework portability](docs/workflow-framework-portability.md):
  portability/source architecture.
- [deployments](docs/deployments.md): definition rollout lifecycle.
- [process intelligence](docs/process-intelligence.md): mining, KPIs, prediction.
- [integration capabilities](docs/integrations-p3.md): OCR, iPaaS, RPA, OIDC, MCP.
- [mobile and BPMN](docs/mobile-and-bpmn.md): offline task app and BPMN support.
- [SaaS deployment](docs/saas-deployment.md): self-hosting manifests and limits.
- [UX audit](docs/audit/ux-excellence.md): accessibility and research status.
- [world-class status](docs/research/sota-parity/WORLD_CLASS_STATUS.md): gap ledger.
- [llm.txt](llm.txt): root AI/agent quickstart.
- [audit-2026](docs/audit-2026): audit reports, signoff, runbooks, release evidence.

Per-package READMEs live beside their `pyproject.toml` or `package.json`.

## License

Apache-2.0. A dual-license commercial track is planned.
