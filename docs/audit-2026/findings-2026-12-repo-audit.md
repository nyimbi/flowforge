# Repository audit — gaps, inconsistencies, incomplete implementations

**Date:** 2026-12-04
**Scope:** `/Users/nyimbiodero/src/pjs/flowforge` @ `e995e35` (branch `main`)
**Method:** static reading of `python/`, `js/`, `tests/`, `scripts/ci/`, `.github/workflows/`, plus
four executed probes (planted violation, ratchet run, evaluator comparison, CI wiring trace).
No production code was modified.

**Severity convention**

| Level | Meaning |
|---|---|
| **P0** | Security or correctness claim in the docs is false in the shipped code. |
| **P1** | Silent no-op / data loss / cross-runtime divergence a user will hit. |
| **P2** | Design defect, misleading contract, or gate that cannot fail. |
| **P3** | Documentation drift, dead code, naming inconsistency. |

---

## Summary

| # | Finding | Severity |
|---|---|---|
| 1 | Transition gates are never evaluated at runtime | **P0** |
| 2 | `RbacResolver` port is dead code; no authorization on the fire path | **P0** |
| 3 | All four security ratchets scan `framework/python`, which does not exist | **P0** |
| 4 | Ops dashboard has no tenant filter and no auth dependency | **P0** |
| 5 | `http_call`, `start_subworkflow`, `fork_items`, `hibernate` effects silently do nothing | **P1** |
| 6 | `EntityAdapter` is never called by the engine | **P1** |
| 7 | Python/TS evaluators diverge on 8 operators; the parity fixture avoids them by construction | **P1** |
| 8 | `check_all.sh` — the declared "single source of truth" — runs none of the three non-negotiable gates | **P1** |
| 9 | Five declared `StateKind`s have no `fire()` handling | **P2** |
| 10 | `compact_history()` moves `seq` backwards, permanently breaking CAS | **P2** |
| 11 | `AnalyticsPort` exported but unreachable | **P2** |
| 12 | Idempotency store and JWT revocation are process-local | **P2** |
| 13 | Module docstrings contradict the code they describe | **P2** |
| 14 | Version and path drift across docs, metadata, and scripts | **P3** |

---

## P0-1 — Transition gates are never evaluated at runtime

`GateKind` declares eight gate types:

```python
# python/flowforge-core/src/flowforge/dsl/workflow_def.py:65-74
GateKind = Literal[
    "permission", "documents_complete", "checklist_complete", "approval",
    "co_signature", "compliance", "custom_webhook", "expr",
]
```

`Transition.gates` is populated by the DSL, copied by `compiler/diff.py:155`, counted by
`compiler/catalog.py:32`, and checked for *presence only* by `compiler/validator.py:191`:

```python
has_perm_gate = any(g.kind == "permission" for g in t.gates)
if not has_perm_gate:
    warn(f"transition {t.id!r} touches a lookup but has no permission gate")
```

`engine/fire.py` contains **no reference to `gates`**. Phase 1 selects a transition by
`(from_state, event)` + priority + `Guard`, and commits it. Nothing evaluates an `approval`
gate, a `documents_complete` gate, a `co_signature`, or a `custom_webhook`.

**Impact.** A workflow author who writes

```json
{"id": "approve", "from": "under_review", "to": "approved", "event": "approve",
 "gates": [{"kind": "approval", "tier": 2},
           {"kind": "documents_complete"},
           {"kind": "co_signature"}]}
```

gets a transition that fires on the first `approve` event from anyone. The validator emits a
warning at most. For a framework whose stated purpose is regulated workflow, this is the
central claim and it is not implemented.

**Fix.** Either (a) implement gate evaluation as a Phase-1 predicate — `permission` →
`config.rbac.has_permission`, `documents_complete` → `config.documents.list_for(subject)`,
`approval`/`co_signature` → `config.tasks`, `custom_webhook` → an outbox round-trip with a
synchronous result port — or (b) make `validator.py` a hard **error** for any gate kind the
engine does not evaluate, so the DSL cannot express an unenforced control. Option (b) is a
one-line change and is strictly better than the current silent pass.

---

## P0-2 — `RbacResolver` is dead code; no authorization on the fire path

`config.validate_production_config()` fails closed if `rbac` or `rls` is missing or fake:

```python
# python/flowforge-core/src/flowforge/config.py:57-63
DEFAULT_PRODUCTION_REQUIRED_PORTS = ("tenancy", "rbac", "audit", "outbox", "rls")
```

But `rbac.has_permission(...)` is called from **nowhere** in `flowforge-core`,
`flowforge-fastapi`, or `flowforge-sqlalchemy`. Grep for `rbac.` across `python/` returns only
the port definition, the fake, the two adapters, and the JTBD permission *generator*.

`fire()` accepts a `Principal` and uses it for exactly one thing:

```python
# engine/fire.py:232, 265, 292
actor_user_id=ctx.get("__actor__"),
```

**Impact.** `principal` is provenance, not authority. Any caller who reaches
`POST /instances/{id}/events` can fire any transition, including `approve`, `delete`, or
`publish`. `RlsBinder` is likewise never invoked by the engine; tenant isolation depends
entirely on the host's own query layer.

**Compounding factor:** because `validate_production_config()` *requires* these ports, a host
that wires real `RbacResolver` and `RlsBinder` implementations gets a green production check
while neither object is ever consulted. The check certifies wiring that has no effect.

**Fix.** Call `rbac.has_permission(principal, gate.permission, Scope(tenant_id, instance.id,
wd.subject_kind))` in Phase 1 for every transition carrying a `permission` gate, and make a
missing `principal` on a permission-gated transition an error rather than an implicit allow.

---

## P0-3 — The security ratchets are no-ops in this checkout

`scripts/ci/ratchets/check.sh` runs eight gates. Four of them hardcode a search root that does
not exist in this repository:

```bash
# scripts/ci/ratchets/no_string_interp_sql.sh:28-31
SEARCH_ROOTS=(
    "framework/python"
    "backend/app"
)
```

`framework/` is absent (`ls -d framework` → no such file). The same root appears in
`no_default_secret.sh:33`, `no_eq_compare_hmac.sh:26`, and `no_except_pass.sh:49-52`.

**Executed proof.** Planted a canonical violation and ran the gate:

```bash
printf '\ndef _x():\n\ttry:\n\t\tpass\n\texcept Exception:\n\t\tpass\n' \
  > python/flowforge-core/src/flowforge/_ratchet_probe.py
bash scripts/ci/ratchets/no_except_pass.sh
# exit 0   ← should be 1
```

`git grep` against a nonexistent path returns nothing, the violation counter stays at zero,
and `make audit-2026` prints `[PASS] ratchet no_except_pass.sh`.

**Impact.** The four CLAUDE.md "non-negotiable" rules — no default signing secret, no f-string
SQL, no `==` HMAC comparison, no `except Exception: pass` — are unenforced. The gate is green
because it is blind, not because the code is clean.

**Fix.** Derive the root from `REPO_ROOT` instead of hardcoding, or fail closed when a
`SEARCH_ROOTS` entry does not exist. The latter is one line per script and converts a silent
pass into a loud misconfiguration error.

**Secondary defect in the same files:** `baseline.txt` suppresses violations by *exact line
match*. Any edit that shifts a line re-arms the violation; any edit that moves a violation
onto a baselined line silently suppresses a new one. Baselines should key on
`path:rule:hash(normalised line)`, not on raw text.

---

## P0-4 — Ops dashboard has no tenant scoping and no auth dependency

`build_dashboard_router()` registers twelve routes (`/api/overview`, `/api/instances`,
`/api/audit`, `/api/tasks`, `/`, `/instances`, …). None takes a `Depends(...)`. The queries
are global:

```python
# python/flowforge-fastapi/src/flowforge_fastapi/dashboard.py:1183-1192
rows = await _query(
    f"""
    SELECT id, def_key AS workflow_def, state, tenant_id, created_at, updated_at
    FROM workflow_instances
    {where}
    ORDER BY created_at DESC
    LIMIT :limit OFFSET :offset
    """,
    params,
)
```

`where` is either `""` or `"WHERE state = :state"` — there is no `tenant_id` predicate anywhere
in the file, and the `tenant_id` column is rendered into the table for every tenant's rows.

**Impact.** Conformance invariant 1 ("tenant rows are unreachable across tenants") is asserted
against the RLS policy in `tests/conformance/`, but the adapter that ships a human-facing
console bypasses it entirely. Any deployment that mounts the dashboard exposes every tenant's
instance ids, states, audit events, and task notes to anyone who can reach the URL.

**Fix.** Add `tenant_id = :tenant` to every predicate and a `Depends(get_principal)` on the
router; or refuse to mount the dashboard unless an explicit `authorize: Callable[[Request],
Awaitable[bool]]` is supplied.

**Related:** the same file builds SQL with f-strings (`f"SELECT COUNT(*) FROM workflow_instances
{where}"`, line 1206). Today only a constant fragment is interpolated, so it is not injectable
— but it is precisely the shape `no_string_interp_sql.sh` exists to forbid, and the ratchet
that would have caught a future parameterised `where` is the one that is scanning nothing.

---

## P1-5 — Declared effects silently do nothing

`EffectKind` declares eleven kinds. `_apply_effect` implements seven:

| Kind | Implemented |
|---|---|
| `create_entity` | yes (in-memory append) |
| `update_entity` | audit only |
| `set` | yes |
| `notify` | outbox envelope |
| `audit` | yes |
| `emit_signal` | outbox envelope |
| `compensate` | saga append |
| `start_subworkflow` | **no** |
| `http_call` | **no** |
| `fork_items` | **no** |
| `hibernate` | **no** |

The function ends without an `else`:

```python
# engine/fire.py:296-298
    # `start_subworkflow`, `http_call` are framework-stable but not exercised
    # by unit-level fire; subworkflow.py wraps it.
    return audits, outboxes
```

**Impact.** An author who declares `{"kind": "http_call", "target": "https://..."}` gets a
successful fire, an advanced state, and no outbound request, no audit row, and no log line.
The failure is invisible. This is the worst failure mode for a workflow engine: the audit trail
says the step happened.

**Fix.** Add `else: raise UnsupportedEffectError(effect.kind)` at minimum. If these kinds are
intentionally host-owned, the DSL should require an explicit
`"delegate": "host"` marker so the omission is visible at authoring time.

---

## P1-6 — `EntityAdapter` is never called by the engine

`ports/entity.py` documents `create` / `update` / `lookup` as "called by the engine for
create / update / lookup / saga compensation". In practice:

- `create_entity` appends a dict to `instance.created_entities` (`fire.py:225`) and emits an
  audit row. No `entity_registry` lookup, no adapter call.
- `update_entity` emits an `entity_update_requested` audit row and returns (`fire.py:279-295`).
  The comment is explicit: *"Engine does not own entity storage — host EntityAdapter handles the
  actual update. Audit the intent only."*

**Impact.** `instance.created_entities` is a list of dicts that is serialised into the snapshot
and then ignored. Nothing persists entities, and nothing reconciles them on replay. Replaying a
workflow regenerates fresh `uuid7str()` ids for `create_entity` (line 224), so replay is not
deterministic with respect to entity identity — which contradicts conformance invariant 3's
intent even though the test only exercises operator determinism.

**Fix.** Either wire `entity_registry.for_kind(effect.entity).create(session, payload)` into
Phase 2 (behind `dispatch_ports`, alongside audit/outbox), or remove the port from the
"engine calls these" contract and document entity persistence as entirely host-owned.

---

## P1-7 — Python and TS evaluators disagree on eight operators

Both runtimes are documented as byte-identical over a 250-case fixture
(`tests/cross_runtime/fixtures/expr_parity_v2.json`). The fixture is green. It is green because
it is generated from the Python evaluator and never exercises the divergent surface.

| Operator | Python (`expr/ops/__init__.py`) | TypeScript (`js/flowforge-renderer/src/expr.ts`) |
|---|---|---|
| `not_null` | `x is not None` → `not_null("")` = **true** | `""` counts as null → **false** |
| `is_null` | not registered → `UnknownOperator` | registered, `""` → **true** |
| `concat` | not registered → raises | registered |
| `between` | registered, arity 3 | **absent** → unknown op → `false` |
| `starts_with` | registered, arity 2 | **absent** → `false` |
| `ends_with` | registered, arity 2 | **absent** → `false` |
| `is_empty` | registered, arity 1 | **absent** → `false` |
| `+` | Python `+` (string concat works) | `toNumber` coercion → `NaN` on strings |
| `coalesce` | skips only `None` | skips `None`, `undefined`, **and `""`** |
| `-` | arity 2 (binary only) | accepts 1 arg (unary negation) |

The unknown-operator path makes this worse than a throw. `expr.ts:129-136`:

```ts
if (!OPS.has(op)) {
    // audit-2026 JS-01: unknown ops fall through to false instead of throwing.
    return false;
}
```

So a generated form with `visible_if: {"starts_with": [{"var": "context.kind"}, "claim"]}`
**silently hides the field in the browser** while the Python engine evaluates the same
expression as `true`. The user cannot fill in a field the backend requires, and there is no
error anywhere.

**Fix.** (a) Add `between`, `starts_with`, `ends_with`, `is_empty`, `concat` to the TS runtime;
(b) align `not_null`/`coalesce`/`is_null` null semantics in one direction and document it;
(c) make unknown operators **throw** in the renderer and let the form-render boundary catch and
render a form error, instead of failing closed on visibility; (d) add the divergent cases to
`expr_parity_v2.json` so the invariant can actually fail.

---

## P1-8 — `check_all.sh` runs none of the three non-negotiable gates

`CLAUDE.md` states: *"Three non-negotiable CI gates on every PR: ratchets, conformance,
signoff."* `.github/workflows/flowforge-gate.yml` calls `bash scripts/check_all.sh` and
describes it as *"the single source of truth"*.

`check_all.sh` contains 21 steps: `uv sync`, `pnpm install`, `check_workspace.py`, pyright,
per-package pytest, `pip-audit`, `pnpm audit`, schema drift, JS typecheck, JS test, JTBD regen,
visual DOM, property coverage, i18n, closed-package coverage, PyPI build, polish copy, release
lint, UMS parity, integration, summary.

It never invokes `scripts/ci/ratchets/check.sh`, never runs `tests/conformance`, and never runs
`scripts/ci/check_signoff.py`. Those live in `Makefile:audit-2026` and in the separate
`audit-2026.yml` matrix.

**Impact.** Two workflows with different definitions of "green". A PR that breaks tenant
isolation (a conformance P0) or introduces `except Exception: pass` (a ratchet P0) passes
`flowforge-gate` and only fails `Audit 2026` — if that workflow triggers. `audit-2026.yml`
triggers on `paths: ["**"]` for PRs, so in practice it does run; but the documented claim that
one script is the source of truth is false, and a maintainer debugging a red PR will look in
the wrong place.

**Fix.** Add ratchets + conformance + signoff as steps in `check_all.sh`, or delete the claim
from `CLAUDE.md` and make `flowforge-gate.yml` call `make audit-2026`.

---

## P2-9 — Five declared state kinds have no engine handling

`StateKind` declares eleven values. `fire.py` branches on four:

- `parallel_fork` (line 744)
- `parallel_join` (lines 563, and the join path)
- `manual_review` (line 843)
- `terminal_success` / `terminal_fail` (line 950)

`hibernate`, `subworkflow`, `parallel_map`, `timer`, and `signal_wait` are never inspected.
`hibernate.py` and `subworkflow.py` are host-invoked helpers with explicit disclaimers
(`subworkflow.py:8-10`: *"this module just provides the data shape"*), but the DSL accepts the
state kinds unconditionally and the simulator/validator do not reject them.

**Impact.** `{"kind": "hibernate"}` behaves exactly like an ordinary state: the instance sits in
it, no `woken_at` is recorded, `WakeScheduler` never sees it, and the workflow stalls forever
with no error. Same for `subworkflow` (no child instance is created) and `timer`.

**Fix.** `validator.py` should reject state kinds the engine does not implement, with a
per-kind allowlist that is checked in CI against `fire.py`'s dispatch table. That converts a
silent stall into a compile error.

---

## P2-10 — `compact_history()` moves `seq` backwards and breaks CAS permanently

`SnapshotStore` derives the optimistic-lock version from history length:

```python
# flowforge-sqlalchemy/.../snapshot_store.py
seq = len(instance.history)
```

`compact_history()` reassigns history to a shorter list:

```python
# engine/hibernate.py:146-153
n = len(instance.history)
if n <= _HISTORY_COMPACT_THRESHOLD:
    return 0
compacted = n - keep
summary = f"[compacted {compacted} earlier entries]"
instance.history = [summary] + instance.history[-keep:]
```

After compaction on a 10 000-entry instance, `seq` drops from 10 000 to ~50. The next
`compare_and_put(instance, expected_seq=<stored 10000>)` fails with `SnapshotConflict`
forever, because the stored row still says 10 000 and the instance now derives 50.

**Impact.** Any long-running instance that hibernates and compacts becomes unwritable. The two
features are individually correct and jointly broken.

**Fix.** Give `Instance` an explicit monotonically increasing `seq: int` that is incremented on
fire and never derived from a list length; or have `compact_history` preserve the removed count
in a `history_compacted` field that `seq` adds back.

---

## P2-11 — `AnalyticsPort` is exported but unreachable

`ports/analytics.py` defines `AnalyticsPort`; `ports/__init__.py:20,51` exports it. It is
absent from `PORT_NAMES`, `RuntimeConfig`, `reset_to_fakes()`, and
`DEFAULT_PRODUCTION_REQUIRED_PORTS`.

**Impact.** A host cannot configure it (`RuntimeConfig` has no attribute), tests cannot reset
it, and `validate_production_config` will never complain that it is missing. It is a protocol
with no wiring. `CLAUDE.md` says "14 port ABCs", `README.md` says 15, `PORT_NAMES` says 15, and
the codebase contains 16 protocol modules.

**Fix.** Either add `analytics` to `PORT_NAMES` / `RuntimeConfig` / `reset_to_fakes` (it is a
legitimate observability port and the JTBD analytics-taxonomy generator already emits code
expecting it), or delete the module. Do not leave a third state.

---

## P2-12 — Idempotency and revocation are process-local

```python
# flowforge-fastapi/.../registry.py:250
_idempotency_store = IdempotencyStore()
```

An unbounded dict keyed by `(tenant_id, idempotency_key)`, with no TTL and no eviction. Under
`uvicorn --workers N` or any multi-pod deployment, a retried request routed to a different
worker re-executes the fire. `Idempotency-Key` is *required* by `_require_idempotency_key`
(a 400 if absent) but only *honoured* within one process.

Same shape in `flowforge-jtbd-hub/token_revocation.py:49` — an in-memory `RevocationList` with
TTL eviction, while the module docstring advertises a
`flowforge_jwt_revocation_propagation_seconds` histogram "for alerting on stale-cache
propagation lag in distributed deployments". The metric measures a delay that the
implementation cannot produce, because there is no propagation.

**Fix.** Document both as single-process-only in the module docstrings and in
`validate_production_config`, or ship the Postgres/Redis-backed implementations the docstrings
already reference. At minimum, make `mount_routers` refuse a non-`InMemory` idempotency store
when it detects multiple workers.

---

## P2-13 — Module docstrings contradict the code

| File | Docstring says | Code does |
|---|---|---|
| `engine/_fork.py:1-8` | *"These functions are NOT YET WIRED through `engine.fire()`"* | `fire.py:740,757` imports `make_fork_tokens` and builds tokens |
| `engine/dynamic_fork.py:8-12` | *"The actual engine wiring happens in `fire.py` which calls `begin_fork` on entry to a `parallel_map` state"* | `fire.py` has no `parallel_map` or `begin_fork` reference |
| `expr.ts:4-8` | fixture at `framework/tests/cross_runtime/...` | fixture is at `tests/cross_runtime/...` |
| `ports/entity.py:4-5` | *"The engine calls these for create / update / lookup"* | no call sites in `fire.py` |

**Impact.** `_fork.py` and `dynamic_fork.py` describe opposite states of the same subsystem. A
new contributor reading `_fork.py` will conclude parallel fork is unimplemented and may
reimplement it; one reading `dynamic_fork.py` will conclude `parallel_map` is wired and build
on a state kind that does nothing. Both files are in the same package.

**Fix.** Treat docstrings as part of the contract: the `_fork.py` header is stale by two
releases and should be deleted, and `dynamic_fork.py` should say "not wired; `parallel_map`
is rejected by the validator until E-xx lands".

---

## P3-14 — Version and layout drift

**Versions.** `pyproject.toml` and `CHANGELOG.md` top out at `0.5.0` / `0.5.x`;
`README.md`, `docs/flowforge-handbook.md:3`, and `CLAUDE.md` describe a "v0.6.0 hardening"
state. `docs/flowforge-handbook.md` is candid about it (*"Package metadata still reports
0.5.0 … until the formal version bump"*), but `CLAUDE.md` is not, and `flowforge status` will
report the metadata value.

**Port count.** 14 (`CLAUDE.md`) vs 15 (`PORT_NAMES`, README) vs 16 modules (15 + `analytics`).

**Layout.** Three different roots are referenced for the same tree:

- `framework/python` — four ratchet scripts, `expr.ts`
- `python/` — everything else, including `no_design_token_hardcode.sh`'s fallback
- `backend/app` — the UMS parity scripts, which correctly skip when absent

The `framework/` prefix is a leftover from a pre-monorepo layout. It is the direct cause of
P0-3.

**Domain packages.** 30 `flowforge-jtbd-<domain>` packages are `[tool.uv] package = false` at
`0.0.1`, gated on E-48a/E-48b. This is intentional and documented, but it means `uv sync`
builds them and `check_all.sh` step 5 runs their tests while they cannot be installed,
published, or imported by a host.

**Uncommitted work.** `python/flowforge-jtbd-legal/src/flowforge_jtbd_legal/examples/bundle.json`
is modified in the working tree. It is the only dirty file; it was not touched by this audit.

---

## Reproduction appendix

```bash
# P0-3: ratchets are blind
printf '\ndef _x():\n\ttry:\n\t\tpass\n\texcept Exception:\n\t\tpass\n' \
  > python/flowforge-core/src/flowforge/_ratchet_probe.py
bash scripts/ci/ratchets/no_except_pass.sh; echo "exit=$?"   # 0
rm -f python/flowforge-core/src/flowforge/_ratchet_probe.py

# P0-1: gates never read by the engine
grep -c "gates" python/flowforge-core/src/flowforge/engine/fire.py    # 0

# P0-2: rbac never consulted
grep -rn "rbac\.has_permission" --include=*.py python | grep -v tests  # (empty)

# P0-4: dashboard has no tenant predicate
grep -c "tenant_id = :" python/flowforge-fastapi/src/flowforge_fastapi/dashboard.py  # 0

# P1-7: operator sets differ
grep -o 'register("[a-z_!=<>+*/% -]*"' python/flowforge-core/src/flowforge/expr/ops/__init__.py | sort
sed -n '/const OPS = new Set/,/]);/p' js/flowforge-renderer/src/expr.ts
```

---

## Suggested order of work

1. **P0-3** (one line per script) — restore the security gates before anything else, because
   every other fix lands through them.
2. **P0-1 + P0-2** together — gates and RBAC are the same code path; implementing one without
   the other leaves the control unenforced.
3. **P0-4** — tenant predicate + auth dependency on the dashboard.
4. **P1-5** — `else: raise` on unsupported effects. Cheap, and it converts silent corruption
   into a visible error.
5. **P1-7** — close the evaluator divergence and add the missing cases to the fixture.
6. **P1-8** — reconcile the two CI definitions.
7. **P2-9, P2-10** — validator allowlist and an explicit `seq` field.
8. Remaining P2/P3 as cleanup.

---

## Not verified

- Behaviour against a live Postgres instance (`SnapshotStore` CAS, RLS policies) — the audit
  read the code and the conformance stubs, not a running database.
- `tests/integration/` and `tests/audit_2026/` were not executed end to end; only
  `scripts/ci/ratchets/no_except_pass.sh` was run.
- The `js/` workspace was read, not typechecked.
- Whether `Audit 2026` is actually a required check in branch protection — that lives in
  repository settings, not in the tree.
