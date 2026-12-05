# M2: Human task inbox

Status: not started. Depends on: M0. M1 is needed only for task due times (U2-6 uses `business_deadline`, which can be stubbed until M1 lands). Blocks: M5 (task views), M7 (review gate).

Decision IDs (T-xx) are in `decisions.md`.

## Goal

A person can see the work assigned to them or their group, claim it, complete it with a decision and form values, and have the workflow move on. Every action is audited. Two people cannot both claim the same task.

## Existing code this milestone touches

| Symbol | File | Use |
|---|---|---|
| `manual_review` state kind | `python/flowforge-core/src/flowforge/dsl/workflow_def.py` (`StateKind`) | creates tasks |
| `State.form_spec_id` | same file | the task's form |
| `FormSpec`, `Field`, `FieldKind`, `FormFieldOption` | `python/flowforge-core/src/flowforge/dsl/form_spec.py` | validation (U2-3) |
| `RbacResolver.has_permission(principal, permission, scope)`, `list_principals_with(permission, scope)` | `python/flowforge-core/src/flowforge/ports/rbac.py` | candidates, authorisation |
| `Principal`, `Scope`, `PermissionName` | `python/flowforge-core/src/flowforge/ports/types.py` | types |
| `fire_request(wd, instance, request)`, `FireRequest` | `python/flowforge-core/src/flowforge/engine/request.py` | completion |
| `InstanceStore.create_instance`, `get_for_tenant`, `put` | `python/flowforge-fastapi/src/flowforge_fastapi/registry.py` (line 124) | create, load and save the instance (G-18) |
| `SqlAlchemyIdempotencyStore` | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/idempotency_store.py` | not changed; `FireRequest.idempotency_key` already protects completion |
| `WorkflowEventsHub` | `python/flowforge-fastapi/src/flowforge_fastapi/ws.py` (line 51) | live task events (U2-9) |
| `router_runtime.py` (`HTTPException` pattern, line 259) | `python/flowforge-fastapi/src/flowforge_fastapi/router_runtime.py` | new `tasks` router |
| `FormRenderer` | `js/flowforge-renderer/src/FormRenderer.tsx` (line 151) | rendering the task form |

New files:
- `python/flowforge-core/src/flowforge/ports/task_inbox.py` (port ABC and view models)
- `python/flowforge-core/src/flowforge/dsl/form_validation.py` (pure validator, T-11)
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/human_task_models.py`
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/task_inbox.py` (SQLAlchemy adapter `SqlAlchemyTaskInbox`)
- Alembic revision `r4_human_tasks.py` (confirm the number with `ls` first; M1 uses `r3`)
- `python/flowforge-fastapi/src/flowforge_fastapi/tasks_router.py`
- `python/flowforge-fastapi/tests/test_tasks_router.py`
- `js/flowforge-ops-console/` is M5. This milestone adds only the renderer-based task form view in `js/flowforge-renderer` if needed (U2-10).

## Port contract

File `python/flowforge-core/src/flowforge/ports/task_inbox.py`:

```python
from datetime import datetime
from typing import Any, Literal, Protocol
from dataclasses import dataclass

TaskStatus = Literal["open", "claimed", "completed", "cancelled"]

@dataclass(frozen=True)
class HumanTaskSpec:
    instance_id: str
    tenant_id: str
    def_key: str
    state: str
    seq: int
    title: str
    form_spec_id: str | None
    allowed_events: list[str]
    form_values: dict[str, Any]
    due_at: datetime | None
    candidate_ids: list[str]          # resolved by the caller, at most 500 (T-03)

@dataclass(frozen=True)
class HumanTaskView:
    id: str
    tenant_id: str
    instance_id: str
    state: str
    title: str
    status: TaskStatus
    assignee_id: str | None
    priority: int
    due_at: datetime | None
    version: int
    allowed_events: list[str]
    form_spec_id: str | None
    candidates_truncated: bool

class TaskInboxPort(Protocol):
    async def create(self, spec: HumanTaskSpec, *, now: datetime) -> str: ...
    async def claim(self, *, task_id: str, tenant_id: str, principal_id: str, expected_version: int, now: datetime) -> HumanTaskView: ...
    async def release(self, *, task_id: str, tenant_id: str, principal_id: str, now: datetime) -> HumanTaskView: ...
    async def reassign(self, *, task_id: str, tenant_id: str, to_principal_id: str, now: datetime) -> HumanTaskView: ...
    async def delegate(self, *, task_id: str, tenant_id: str, from_principal_id: str, to_principal_id: str, until: datetime, now: datetime) -> None: ...
    async def complete(self, *, task_id: str, tenant_id: str, principal_id: str, decision: str, values: dict[str, Any], now: datetime) -> HumanTaskView: ...
    async def cancel(self, *, instance_id: str, state: str, seq: int, now: datetime) -> int: ...
    async def list(self, *, tenant_id: str, principal_id: str, scope: Literal["mine", "group", "all"], status: TaskStatus, limit: int, cursor: str | None) -> tuple[list[HumanTaskView], str | None]: ...
```

Errors raised by the adapter (define in `ports/task_inbox.py`):

```python
class TaskNotFound(LookupError): ...
class TaskConflict(RuntimeError): ...        # maps to HTTP 409
class TaskNotAllowed(PermissionError): ...   # maps to HTTP 403
class TaskInvalid(ValueError): ...           # maps to HTTP 422, carries .errors: list[FieldError]
```

`expected_version` in `claim` is the version the client saw. The UPDATE in U2-5 requires it.

## State machine (human_tasks.status)

```
open --claim--> claimed --complete--> completed
open --cancel--> cancelled
claimed --cancel--> cancelled
claimed --release--> open        (assignee only; version + 1)
claimed --reassign--> claimed    (manager; assignee changes; version + 1)
```

Every other transition is refused with `TaskConflict`. `completed` and `cancelled` are final.

## Work units

### U2-1. Core port and error types

Create `ports/task_inbox.py` exactly as the contract above. Add `TaskInboxPort` to `PORT_NAMES` in `python/flowforge-core/src/flowforge/config.py` (G-12). Update the port count in `docs/flowforge-handbook.md` and the conformance expectation.

Test `python/flowforge-core/tests/unit/test_task_inbox_port.py`:
- `port_is_protocol`: `TaskInboxPort` is a `Protocol` (`typing.runtime_checkable` is not needed).
- `errors_map`: `TaskInvalid(errors=[]).errors == []`.

Commit: `feat(core): TaskInboxPort contract`

### U2-2. Form validation (pure)

File `python/flowforge-core/src/flowforge/dsl/form_validation.py`. The contract and rules are T-11 in `decisions.md`. Implement exactly these signatures:

```python
@dataclass(frozen=True)
class FieldError:
    field: str
    code: Literal["required", "unknown_field", "type", "min", "max", "min_length", "max_length", "pattern", "enum", "format"]
    message: str

def validate_form_values(spec: FormSpec, values: dict[str, Any]) -> list[FieldError]: ...
```

Implementation notes for each kind (T-11 lists the rule; this is the method):
- Iterate `spec.fields`. For each, read `values.get(field.id)`.
- Missing or `None` or `""` on a required field gives `required`. Skip the other checks for that field.
- Missing and not required: no error.
- After the loop, any key in `values` not in the spec gives `unknown_field`.
- `text` and `textarea`: `isinstance(v, str)`. Then `validation` keys `min_length`, `max_length` (`len(v)`), and `pattern` (`re.fullmatch(pattern, v)`).
- `number`: `isinstance(v, (int, float)) and not isinstance(v, bool)`. Then `min`, `max`.
- `money`: a dict with `amount` (string matching `^-?\d+(\.\d{1,4})?$`) and `currency` (three uppercase letters). Otherwise `format`.
- `date`: `date.fromisoformat(v)`; on `ValueError` give `format`.
- `datetime`: `datetime.fromisoformat(v)`, then reject naive (`tzinfo is None`) with `format`.
- `enum`: `v in {o.v for o in field.options}`, else `enum`.
- `boolean`: `isinstance(v, bool)`, else `type`.
- `party_ref`, `document_ref`, `lookup`: non-empty string, else `type`.
- `email`: pattern `^[^@\s]+@[^@\s]+\.[^@\s]+$`, else `pattern`.
- `phone`: pattern `^[+0-9 ()-]{4,}$` (identical to `js/flowforge-renderer/src/validators/ajv.ts`).
- `address`: a dict with string `line1`, `city`, and `country` matching `^[A-Z]{2}$`. Missing or wrong gives `format`.
- `signature`: string starting `data:image/png;base64,` and decoded length at most 200 KB, else `format`.
- `file`: non-empty string, else `type`.

Tests `python/flowforge-core/tests/unit/test_form_validation.py` (name, input, expected):

| name | input | expected |
|---|---|---|
| `required_missing` | field `name` text required, values `{}` | `[FieldError("name","required",...)]` |
| `required_empty_string` | `{"name": ""}` | `required` |
| `unknown_key` | `{"zzz": 1}` with spec field `name` optional | `unknown_field` on `zzz` |
| `text_max_length` | `max_length: 3`, value `"abcd"` | `max_length` |
| `number_rejects_bool` | `True` for a number field | `type` |
| `money_bad_amount` | `{"amount": "1.23456", "currency": "USD"}` | `format` (five decimals) |
| `money_ok` | `{"amount": "-10.5", "currency": "KES"}` | `[]` |
| `datetime_naive` | `"2026-06-01T10:00:00"` | `format` |
| `enum_not_option` | value `"x"`, options `a`,`b` | `enum` |
| `phone_ok` | `"+254 700 000000"` | `[]` |
| `phone_bad` | `"abc"` | `pattern` |
| `address_missing_country` | no `country` key | `format` |
| `signature_too_large` | valid prefix, 300 KB payload | `format` |

Add the same phone and money cases to `tests/cross_runtime/fixtures/` so the TypeScript validator in `js/flowforge-renderer` is checked against them (T-11, G-16 parity rule). Both runtimes must produce the same codes.

Commit: `feat(core): form value validation for human tasks`

### U2-3. Table and migration

File `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/alembic_bundle/versions/r4_human_tasks.py`.

Tables (decision T-02 and T-03, DDL summary):

`human_tasks`: columns exactly as T-02. Types: `id` String(36) pk; `tenant_id` String(64); `instance_id` String(36); `def_key` String(255); `state` String(128); `seq` Integer; `title` String(255); `form_spec_id` String(128) null; `allowed_events` JsonB not null; `form_values` JsonB not null default `{}`; `status` String(16) not null; `assignee_id` String(128) null; `priority` Integer not null default 0 with CHECK `priority between -10 and 10`; `due_at` timestamptz null; `candidates_truncated` Boolean not null default false; `version` Integer not null default 0; `completed_by` String(128) null; `completion_event` String(128) null; `completion_payload` JsonB null; `created_at`, `claimed_at` (null), `completed_at` (null), `updated_at` timestamptz not null.
- Unique `(instance_id, state, seq)` named `uq_human_task_instance_state_seq`.
- Index `ix_human_tasks_inbox` on `(tenant_id, status, due_at, id)`.
- Index `ix_human_tasks_assignee` on `(tenant_id, assignee_id, status)`.
- CHECK `status in ('open','claimed','completed','cancelled')`.

`human_task_candidates`: `task_id` String(36) FK to `human_tasks.id` ON DELETE CASCADE, `tenant_id` String(64), `principal_id` String(128). Primary key `(task_id, principal_id)`. Index `ix_candidates_principal` on `(tenant_id, principal_id)`.

`human_task_delegations`: `id` String(36) pk, `task_id` FK, `from_principal` String(128), `to_principal` String(128), `until` timestamptz not null, `created_at` timestamptz not null. Index on `(task_id, to_principal)`.

Downgrade drops the three tables in reverse order.

Test `python/flowforge-sqlalchemy/tests/test_alembic_r4.py` (scratch database through `FLOWFORGE_TEST_PG_URL`):
- `upgrade_downgrade_round_trip`.
- `duplicate_task_for_same_state_seq_rejected`: second insert raises `IntegrityError`.
- `priority_out_of_range_rejected`: priority 11 raises `IntegrityError`.

Commit: `feat(sqlalchemy): human task, candidate, and delegation tables`

### U2-4. Creation from the engine

Engine change in `python/flowforge-core/src/flowforge/engine/fire.py`. When a transition enters a state of kind `manual_review`, add one `OutboxEnvelope` of kind `wf.human_task.create` in Phase 2. Use the same helper pattern as `_timer_envelope` in M1 U1-6.

Body (exact keys): `instance_id`, `tenant_id`, `def_key`, `state`, `seq`, `form_spec_id`, `allowed_events`, `due_at` (ISO or null, from the state's SLA if any; `null` until M1 lands), `title` (the state's `name` unless the DSL gives a title; there is no DSL title field in v1, so use the state name).

`allowed_events` is every `Transition.event` whose `from_state` is this state. Sorted, deduplicated.

`dedupe_key = f"htask:{instance_id}:{seq}:{state}"`.

Candidates are not in the envelope. The handler resolves them (U2-5), so the engine stays I/O-free.

Cancellation: when a fire leaves a `manual_review` state, emit `wf.human_task.cancel` with body `{instance_id, state, seq}` and `dedupe_key = f"htask-cancel:{instance_id}:{seq}:{state}"`.

Tests `python/flowforge-core/tests/unit/test_fire_human_task_envelopes.py`:
1. `manual_review_entry_emits_create`: envelope kind, body keys, `allowed_events == ["approve", "reject"]` for a state with those two outgoing transitions (use that DSL).
2. `leaving_emits_cancel`: fire `approve`; outbox contains `wf.human_task.cancel`.
3. `rejected_fire_emits_nothing`: a fire blocked by a guard produces no envelope.

Commit: `feat(core): human task create and cancel envelopes`

### U2-5. Handler: insert task and candidates

Put the handler in the SQLAlchemy adapter, `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/task_inbox.py`.

```python
class SqlAlchemyTaskInbox:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], rbac: RbacResolver, audit: AuditSink) -> None: ...

    async def create(self, spec: HumanTaskSpec, *, now: datetime) -> str:
        """Insert the task row and up to 500 candidate rows in one transaction (T-03, T-04).
        If the (instance_id, state, seq) row exists, return its id and change nothing (idempotent).
        Writes audit `task.created`. If candidates exceed 500, set candidates_truncated and audit `task.candidates_truncated`."""
```

The envelope handler resolves candidates before calling `create`:

```python
candidates = await rbac.list_principals_with(permission="workflow.task.claim", scope=Scope(tenant_id=..., def_key=...))
```

Read `Scope` in `ports/types.py` for its fields before writing the call. Keep the first 500 by principal id, sorted.

`claim` (T-05), exact SQL with bound parameters:

```sql
UPDATE human_tasks
SET status = 'claimed', assignee_id = :p, claimed_at = :now, version = version + 1, updated_at = :now
WHERE id = :id AND tenant_id = :t AND status = 'open' AND version = :v
```

Before running it: load the row. Check `principal_id` is in `human_task_candidates` for the task (else `TaskNotAllowed`), and call `rbac.has_permission(principal, "workflow.task.claim", scope)` (else `TaskNotAllowed`). If the UPDATE rowcount is 0, raise `TaskConflict("task is no longer open")`.

Also in this unit: `release` (T-06), `reassign` (T-07), `cancel`. Each is a single UPDATE with the same WHERE pattern and a version check.

Tests `python/flowforge-sqlalchemy/tests/test_task_inbox.py` (real Postgres):
1. `create_is_idempotent`: call `create` twice with the same key. One row. Second returns the same id.
2. `candidates_capped_at_500`: 600 candidates in. 500 rows, `candidates_truncated` true, audit row `task.candidates_truncated`.
3. `concurrent_claim_one_winner`: 10 coroutines call `claim` on one open task, each with `expected_version=0`, using `asyncio.gather` on separate sessions. Exactly one returns a view. Nine raise `TaskConflict`. Canary: run once with the `AND version = :v` clause removed in a scratch copy and record that more than one claim succeeds. The test is not trusted until that canary fails.
4. `non_candidate_claim_refused`: `TaskNotAllowed`, row unchanged.
5. `release_only_by_assignee`: another principal gets `TaskNotAllowed`.

Commit per sub-step: `feat(sqlalchemy): task create with capped candidate snapshot`, then `feat(sqlalchemy): claim, release, reassign, cancel with version checks`.

### U2-6. Delegation

`delegate` (T-08): the assignee inserts a row in `human_task_delegations` with `until` in the future (`until > now`, else `TaskInvalid`). Max delegation length 14 days (`TaskInvalid` beyond it). Audit `task.delegated`.

A delegate is "active" when a delegation row exists for `(task_id, principal)` with `until > now`. Completion (U2-7) accepts the assignee or an active delegate.

Test `test_delegation.py`:
- `delegate_can_complete_within_window`.
- `delegate_refused_after_until`: with `now` past `until`, `TaskNotAllowed`.
- `delegation_over_14_days_refused`.

Commit: `feat(sqlalchemy): time-boxed task delegation`

### U2-7. Completion

`complete` (T-09). Steps in exact order, all in one transaction:
1. Load the task by `id` and `tenant_id`. Not found: `TaskNotFound`.
2. Caller must be the assignee or an active delegate. Else `TaskNotAllowed`.
3. `status` must be `claimed`. Else `TaskConflict`.
4. `decision` must be in `allowed_events`. Else `TaskInvalid` with an error `FieldError(field="decision", code="enum", message=...)`.
5. Run `validate_form_values(spec, values)` when `form_spec_id` is set. Errors: `TaskInvalid(errors=...)`.
6. UPDATE the row: `status='completed'`, `completed_by`, `completion_event=decision`, `completion_payload=values`, `completed_at=now`, `version=version+1`, `updated_at=now`, with `WHERE ... AND status='claimed'`.
7. Load the instance with `InstanceStore.get_for_tenant(instance_id, tenant_id=tenant_id)`. Call `fire_request(wd, inst, FireRequest(event=decision, tenant_id=tenant_id, idempotency_key=f"task:{task_id}:complete", payload=values, principal=principal))` (the principal type is `Principal`; build it from `principal_id` with the host's `TenancyResolver` or the caller's own `Principal`). Then `InstanceStore.put(inst, tenant_id=tenant_id)`.
8. If the fire is blocked (`FireBlocked`) or raises, roll the transaction back and raise `TaskConflict(reason)`.

Because the fire runs in the same transaction as the task update, a blocked fire leaves the task `claimed`. This is the required property.

Tests `test_task_complete.py`:
1. `complete_moves_instance`: task on state `review` with `allowed_events=["approve","reject"]`. Complete with `decision="approve"`. Instance state is the `approve` target. Task row `completed`.
2. `invalid_decision_422`: `decision="maybe"` gives `TaskInvalid` with code `enum`. Row still `claimed`.
3. `blocked_fire_rolls_back` (canary): a transition with a guard that is false. `TaskConflict`. Row still `claimed`. Canary: temporarily make the transaction commit before the fire and assert the test fails. Record that.
4. `double_complete_idempotent`: second `complete` gets `TaskConflict` (not 'completed' twice).

Commit: `feat(sqlalchemy): task completion fires the workflow event in one transaction`

### U2-8. Inbox list

`list` (T-12):
- `scope="group"` (default): rows where the caller is in `human_task_candidates`.
- `scope="mine"`: `assignee_id = principal` or an active delegate.
- `scope="all"`: requires `workflow.task.reassign`, else `TaskNotAllowed`.
- Default `status="open"`, default `limit=50`, `1 <= limit <= 100`, else `TaskInvalid`.
- Order `(due_at NULLS LAST, priority DESC, id)`.
- Cursor: `base64url(json.dumps([due_at_iso_or_null, priority, id]))`. Decoding a bad cursor raises `TaskInvalid`.
- Use keyset pagination (`WHERE (due_at, priority, id) > ...`). Do not use OFFSET.

Test: `list_pages_without_duplicates`: 120 tasks, pages of 50. The union of pages equals 120 ids, no duplicates, no gaps. Cursor for page 3 is not reused.

Performance check (acceptance): 100,000 open tasks seeded by a SQL `generate_series`. `EXPLAIN` on the first page uses `ix_human_tasks_inbox`. p95 under 150 ms on the CI database, recorded in the PR.

Commit: `feat(sqlalchemy): inbox list with keyset pagination`

### U2-9. HTTP router

File `python/flowforge-fastapi/src/flowforge_fastapi/tasks_router.py`. Build with `build_tasks_router(inbox: TaskInboxPort, auth: Callable[..., Principal], ...)`. Same dependency pattern as `router_runtime.py`.

Endpoints and status codes:

| method and path | body | success | errors |
|---|---|---|---|
| `GET /tasks?scope&status&limit&cursor` | none | 200 `{items: [...], next_cursor}` | 400 bad params, 403 |
| `GET /tasks/{id}` | none | 200 | 404 |
| `POST /tasks/{id}/claim` | `{expected_version}` | 200 | 403, 404, 409 |
| `POST /tasks/{id}/release` | `{}` | 200 | 403, 404, 409 |
| `POST /tasks/{id}/reassign` | `{to_principal_id}` | 200 | 403, 404, 409 |
| `POST /tasks/{id}/delegate` | `{to_principal_id, until}` | 204 | 403, 404, 422 |
| `POST /tasks/{id}/complete` | `{decision, values}` | 200 | 403, 404, 409, 422 |

Error body: `TaskInvalid` gives 422 with `detail` as a list of `{"field","code","message"}`. Other errors give `detail` as a string (G-08).

Every mutating route requires an `Idempotency-Key` header (same check as `router_runtime.py`, line 259). Store it in the audit event payload. Replaying the same key on `complete` returns the stored result (the `FireRequest` idempotency key already guarantees this).

Tests `python/flowforge-fastapi/tests/test_tasks_router.py` (use `httpx.AsyncClient` against the app, real database from the adapter tests):
- `claim_requires_idempotency_key`: 400 without the header.
- `claim_409_on_stale_version`.
- `complete_422_carries_field_list`: `detail[0]["field"] == "amount"`.
- `list_403_for_all_without_permission`.

Commit: `feat(fastapi): task inbox router`

### U2-10. Live updates

Publish to `WorkflowEventsHub` (`ws.py`) on topic `tasks:<tenant_id>` after each committed change (T-13). Message types: `task.created`, `task.claimed`, `task.released`, `task.reassigned`, `task.completed`, `task.cancelled`. Payload: `{id, status, version, instance_id, state}`.

Publish after commit, not inside the transaction. A rolled-back change must not be announced.

Test `test_task_events.py`: subscribe to the topic, claim a task, receive one `task.claimed` with `version` 1. A rolled-back complete (blocked fire) sends nothing.

Commit: `feat(fastapi): task events on the workflow stream`

### U2-11. Form rendering in the designer host

Renderer: the task view uses `FormRenderer` (`js/flowforge-renderer/src/FormRenderer.tsx`, export `FormRenderer`). Add an optional `readOnly` prop only if it is missing (check first with `rg -n readOnly js/flowforge-renderer/src/FormRenderer.tsx`). Do not add a new renderer.

Test: `js/flowforge-renderer/__tests__/` (vitest) renders the phone and money fixtures and asserts the same error codes as U2-2.

Commit: `feat(renderer): read-only form mode and shared validation fixtures`

## Flag

`tasks.enabled` (T-14, default false). When false, the `tasks` router returns 404 and `wf.human_task.create` is still emitted so turning the flag on needs no backfill; the handler is paused by the outbox drain worker until the flag is true.

## Acceptance criteria

- Every named test above passes. Canaries (concurrent claim without the version clause, complete without the transaction) were run and failed, and the output is recorded in the PR.
- `uv run pytest python/flowforge-core/tests -q` and `python/flowforge-sqlalchemy/tests`, `python/flowforge-fastapi/tests` pass.
- Ratchets pass. No f-string SQL; every query uses bound parameters.
- `make audit-2026-conformance-p0` passes. The port count is updated in `docs/flowforge-handbook.md`.
- Performance: p95 list under 150 ms at 100,000 open tasks, recorded.
- Accessibility of the list and task form: the renderer's read-only form passes the same screen-reader checklist used in `js/flowforge-host-test/SCREEN_READER_PASS.md` for form fields. Add rows to that checklist for the task view. Do not mark them passed without a human run.
- docs-qa clean. `docs/tasks.md` written: state machine, endpoints, error table, permissions.

## Commit order

1. `feat(core): TaskInboxPort contract` (U2-1)
2. `feat(core): form value validation for human tasks` (U2-2)
3. `feat(sqlalchemy): human task, candidate, and delegation tables` (U2-3)
4. `feat(core): human task create and cancel envelopes` (U2-4)
5. `feat(sqlalchemy): task create with capped candidate snapshot` (U2-5a)
6. `feat(sqlalchemy): claim, release, reassign, cancel with version checks` (U2-5b)
7. `feat(sqlalchemy): time-boxed task delegation` (U2-6)
8. `feat(sqlalchemy): task completion fires the workflow event in one transaction` (U2-7)
9. `feat(sqlalchemy): inbox list with keyset pagination` (U2-8)
10. `feat(fastapi): task inbox router` (U2-9)
11. `feat(fastapi): task events on the workflow stream` (U2-10)
12. `feat(renderer): read-only form mode and shared validation fixtures` (U2-11)
13. `docs(tasks): inbox state machine and endpoint reference`

Push after each commit. No AI attribution lines.

## Not in scope

- Comments on tasks (an append-only table is a later plan).
- SLA chips in the inbox UI (M5 ops console).
- Attachments and document upload (the `file` field stores a document id only).
