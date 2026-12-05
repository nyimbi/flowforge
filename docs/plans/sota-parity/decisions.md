# Decisions

Every product and technical choice the milestone specs need is recorded here. An implementer does not decide anything that appears in this file, and does not change one without a new entry that supersedes it. Where a decision changes the earlier summary plan (`docs/plans/sota-parity-plan.md`), the entry says so.

Status values: **Decided** (binding), **Superseded** (replaced by a later entry, shown with its successor).

## Global

**G-01. Specs are binding.** The milestone files in this folder take precedence over the summary plan. Where they differ, the milestone file wins.

**G-02. Core stays I/O-free.** `python/flowforge-core` gains pure functions, dataclasses, pydantic models and port ABCs. It never imports a database driver, an HTTP client, or a clock other than an injected `now`. Database and network code lives in adapter packages.

**G-03. Outbox-first side effects.** A new engine behaviour that needs a write (a task row, a timer row, an AI call) emits an `OutboxEnvelope` during Phase 2. The envelope is dispatched only if the fire commits, so a rolled-back fire leaves no side effect. Host or adapter handlers perform the write and must be idempotent on `dedupe_key`. This follows the pattern already used by `_enter_subworkflow` (`wf.subworkflow.start`).

**G-04. Envelope kinds are namespaced `wf.<area>.<action>`.** New kinds: `wf.timer.armed`, `wf.timer.fire`, `wf.timer.cancelled`, `wf.timer.paused`, `wf.timer.resumed`, `wf.schedule.fire`, `wf.human_task.create`, `wf.human_task.cancel`, `wf.escalation.action`, `wf.ai.call`, `wf.ops.force_transition`. Existing kinds kept as they are: `wf.subworkflow.start`, `wf.state_changed`.

**G-05. Dedupe keys.** Every envelope carries `dedupe_key` built as documented in its milestone. Keys are deterministic. Random keys are forbidden for anything that must not double-fire.

**G-06. Identifiers.** New rows use UUID7 strings. `python/flowforge-core` and every new package depend on `uuid6>=2024.1`. Id generation does no I/O, so core may use it. Each package defines `new_id() -> str` returning `str(uuid6.uuid7())`. Core's copy lives in `python/flowforge-core/src/flowforge/ids.py`. Record the resolved version in the M0 research note.

**G-07. Time.** Every stored timestamp is `timestamptz` in UTC. API responses serialise as ISO 8601 with a `Z` suffix. Engine functions take `now: datetime` as a parameter; none calls `datetime.now()` except at the outermost host boundary.

**G-08. API errors.** Match the existing convention: `raise HTTPException(status_code=..., detail="<message>")` (see `python/flowforge-fastapi/src/flowforge_fastapi/router_runtime.py`, the Idempotency-Key check). Validation failures return 422 with `detail` set to a list of `{"field": str, "code": str, "message": str}` objects. Conflicts return 409 with a `detail` string.

**G-09. Migrations.** New tables are Alembic revisions in `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/alembic_bundle/versions/`, named `r<N>_<slug>.py` with `N` one greater than the highest existing revision (check with `ls`). Never edit an applied revision. Every revision has a working `downgrade()`. The upgrade test in `python/flowforge-sqlalchemy/tests/test_alembic_upgrade.py` must pass on a scratch database.

**G-10. DSL schema is hand-maintained.** `python/flowforge-core/src/flowforge/dsl/schema/workflow_def.schema.json` has no generator. Edit it by hand with every pydantic change. `python/flowforge-core/tests/unit/test_dsl_schema_sync.py` fails when the two disagree, so it is the check.

**G-11. Test placement.** Unit tests: `python/<pkg>/tests/`. Cross-package tests: `tests/integration/` or `tests/conformance/` (E-68). Passing tests belong in `tests/ci/` for CI autodiscovery. Async tests are plain `async def` with no marker. Real Postgres is used through `FLOWFORGE_TEST_PG_URL`; tests create and drop their own scratch database. No mocks except the LLM. HTTP providers are exercised with `pytest-httpserver`.

**G-12. Ports.** Each new port ABC is added to `PORT_NAMES` in `python/flowforge-core/src/flowforge/config.py` and to the conformance checks in `python/flowforge-core/tests/conformance/`. Port counts stated in `docs/flowforge-handbook.md` and `docs/sota-research.md` are updated in the same commit.

**G-13. Permissions.** New permission names are registered at startup through `RbacResolver.register_permission`. Names: `workflow.task.read`, `workflow.task.claim`, `workflow.task.complete`, `workflow.task.reassign`, `workflow.schedule.manage`, `workflow.overview.read`, `workflow.ops.act`, `workflow.ai.enable`, `workflow.ai.use`.

**G-14. Audit.** Every mutating endpoint writes one `AuditEvent` through the `AuditSink` port, with `kind` equal to the action name (for example `task.claimed`, `ops.force_transition`). The payload includes `actor_user_id` (set on the event), the before and after values where relevant, and never raw PII values for fields flagged `pii: true`.

**G-15. Commits.** One logical unit per commit. Stage explicit paths. Check `git diff --cached --stat`. Push after each unit. No AI attribution lines in commits or PRs (per the user's global rules).

**G-16. Prose.** Plans, specs and docs contain no em dashes or en dashes. Run `python3 ~/.claude/scripts/docs_qa.py --root <dir> --errors-only` on every doc folder changed.

**G-18. Instance persistence.** Host code persists instances through `InstanceStore` in `python/flowforge-fastapi/src/flowforge_fastapi/registry.py`: `create_instance(instance, *, workflow_def, tenant_id)` for new instances, `get_for_tenant(instance_id, *, tenant_id)` to load, and `put(instance, *, tenant_id)` to save. Specs use these names. The core `SnapshotStore` protocol (`engine/snapshots.py`) is an in-memory and test seam and is not used by new code.

**G-17. Feature flags.** New behaviour is gated by a setting in the `SettingsPort` (for example `scheduler.enabled`, `tasks.enabled`, `ai.enabled`). Defaults are off in library code and on in the example host. Each milestone lists its flag. Tenant-scoped settings use the key `tenant:<tenant_id>:<name>`, read with `SettingsPort.get(key)`. `SettingsPort.get` takes one key and no tenant argument (`python/flowforge-core/src/flowforge/ports/settings.py`). Global settings use the bare name. Write the key with the helper `tenant_key(tenant_id: str, name: str) -> str` in `python/flowforge-core/src/flowforge/ports/settings.py`, added in M6 U6-1.

## Scheduling and SLA (M1)

**S-01. Trigger model.** `WorkflowDef` gains `triggers: list[Trigger]` (default empty). `Trigger` has fields `id` (string, unique within the def), `kind` (`cron`, `interval`, `once`), `expr` (cron only, five fields), `every_seconds` (interval only, minimum 60, maximum 31536000), `at` (once only, ISO 8601 with offset), `timezone` (IANA name, default `UTC`), `misfire` (`fire_once` or `skip`, default `fire_once`), `misfire_grace_seconds` (default 300, range 0 to 86400), `enabled` (default true), `event` (default `scheduled`), `payload` (object, default `{}`). Exactly one of `expr`, `every_seconds`, `at` must match `kind`, enforced by a model validator.

**S-02. Catch-up is not offered.** The summary plan listed `catch_up`. It is removed. Missed runs fire once (`fire_once`) or are skipped (`skip`). Reason: catch-up replays an unbounded backlog, which is the main source of duplicate work.

**S-03. Cron library.** Use `croniter`, pinned at implementation time to the version the lockfile resolves, and recorded in `docs/research/sota-parity-scheduling/README.md` with its licence checked. No other cron parser.

**S-04. Schedule storage.** Table `workflow_schedules`:

| column | type | notes |
|---|---|---|
| id | string(36) pk | UUID7 |
| tenant_id | string(64) | indexed |
| def_key | string(255) | indexed |
| trigger_id | string(128) | matches `Trigger.id` |
| kind | string(16) | `cron`, `interval`, `once` |
| spec | jsonb | the trigger model as stored |
| timezone | string(64) | default `UTC` |
| next_fire_at | timestamptz | indexed with `enabled` |
| last_fired_at | timestamptz null | |
| enabled | boolean | default true |
| created_at, updated_at | timestamptz | |

Unique `(tenant_id, def_key, trigger_id)`. Index `(enabled, next_fire_at)`.

**S-05. Which version a schedule runs.** A schedule always starts the latest published version of `def_key` at the time of the fire. The fire records the version it used on the new instance (`def_version`). Schedules do not pin versions.

**S-06. Sweep.** The scheduler runs `sweep_once(now)` every `scheduler.interval_seconds` (default 5, range 1 to 60). It selects at most 100 rows:

```sql
SELECT ... FROM workflow_schedules
WHERE enabled AND next_fire_at <= :now
ORDER BY next_fire_at
LIMIT 100
FOR UPDATE SKIP LOCKED
```

For each row, in the same transaction, it computes `fire_at = next_fire_at`, computes the following occurrence `next`, and inserts an outbox row of kind `wf.schedule.fire` with body `{schedule_id, tenant_id, def_key, trigger_id, fire_at, event, payload}` and `dedupe_key = "sched:<schedule_id>:<fire_at utc iso>"`. It then sets `next_fire_at = next` and `last_fired_at = now`, and commits. No leader lock. Any number of workers may run the sweep.

**S-07. Starting the instance.** The outbox handler for `wf.schedule.fire` calls `fire_request` on a new instance, not an existing one. The instance id is UUID7. `subject_id` is `"<schedule_id>:<fire_at utc iso>"`. The `FireRequest.idempotency_key` is the `dedupe_key` from S-06. A duplicate envelope returns the existing result without a second instance.

**S-08. Misfire.** Let `lateness = now - fire_at`. If `lateness <= misfire_grace_seconds`, fire normally. Otherwise: with `fire_once`, fire with payload field `misfired: true` and `lateness_seconds`; with `skip`, do not fire, and write audit kind `schedule.misfire_skipped`. Either way `next_fire_at` moves to the next occurrence after `now`.

**S-09. DST rules.** Occurrences are computed in the trigger's IANA zone with `zoneinfo`.
- A local time that does not exist (spring forward gap) fires at the first instant after the gap, which is the same wall-clock time shifted by the gap length.
- A local time that occurs twice (fall back overlap) fires once, at the first occurrence (`fold=0`).
- Interval triggers ignore DST: they add `every_seconds` to UTC instants.
- Once triggers use the stated offset and ignore the zone.

**S-10. Preview endpoint.** `POST /defs/{key}/triggers/preview` takes `{trigger}` and returns `{occurrences: [iso...]}` with the next 5 occurrences after now. The designer uses this for its preview, so it does not need a JavaScript cron library.

**S-11. Timers table.** Table `workflow_timers`:

| column | type | notes |
|---|---|---|
| id | string(36) pk | |
| tenant_id | string(64) | indexed |
| instance_id | string(36) | indexed |
| state | string(128) | state name when armed |
| seq | integer | `Instance.seq` when armed; part of the dedupe key |
| kind | string(32) | `timer`, `sla_warn`, `sla_breach`, `hibernate_wake`, `signal_timeout`, `subworkflow_timeout` |
| event | string(128) | event to fire when due |
| due_at | timestamptz null | null while paused |
| remaining_seconds | integer null | set while paused |
| clock | string(16) | `calendar` or `business` |
| status | string(16) | `pending`, `paused`, `fired`, `cancelled` |
| created_at, updated_at | timestamptz | |

Index `(status, due_at)`. Unique `(instance_id, state, kind, seq)`.

**S-12. Arming.** The engine's `timer` branch (around `engine/fire.py` line 1026, where `begin_timer` is called) additionally emits `wf.timer.armed` with body `{instance_id, tenant_id, state, seq, kind: "timer", event: "timer_elapsed", due_at}`. SLA arming (S-16) and hibernate arming emit the same envelope with their kind.

**S-13. Firing.** `sweep_timers(now)` selects pending rows with `due_at <= now`, ordered by `due_at`, batch 100, `FOR UPDATE SKIP LOCKED`. For each, it writes outbox `wf.timer.fire` with `dedupe_key = "timer:<id>"` and marks the row `fired`. The handler loads the instance, checks that `state` and `seq` still match (otherwise the row is stale and is cancelled with audit `timer.stale`), and fires `event` with `idempotency_key = "timer:<id>"`.

**S-14. Cancellation.** Leaving a state cancels every `pending` or `paused` row for that instance and state (`wf.timer.cancelled`). The engine does this in Phase 2 whenever it moves out of a state that armed timers.

**S-15. Pausing.** A pause state is `hibernate` or `signal_wait`. Entering one pauses any pending SLA rows with `clock = calendar` (`remaining_seconds = due_at - now`, `due_at = null`, `status = paused`). Leaving it resumes them with `due_at = now + remaining_seconds`. For `clock = business`, remaining is measured in business seconds and resumed through S-18. Only SLA rows with `pause_aware: true` (the existing default) pause.

**S-16. SLA arming.** Entering a state with `sla` arms:
- `sla_warn` at `warn_seconds = floor(breach_seconds * warn_pct / 100)`, when `warn_pct` is set, event `sla_warn`.
- `sla_breach` at `breach_seconds`, event `sla_breach`.

For `clock = calendar`, `due_at = now + seconds`. For `clock = business`, `due_at` comes from S-18.

**S-17. SLA model change.** `Sla` gains `clock: Literal["calendar", "business"] = "calendar"` and `calendar_key: str | None`. `calendar_key` is required when `clock = business` (model validator). The engine and the JSON schema both change (G-10).

**S-18. Business time.** `business_deadline(start, seconds, calendar, now)` returns the UTC instant at which `seconds` of working time have elapsed after `start`. Algorithm:
1. Convert `start` to the calendar timezone.
2. Walk forward day by day. For each date, skip it if it is in `holidays`. Otherwise its working windows are `working_hours[weekday]`, each `{start, end}` as `HH:MM` local times.
3. Within each window that ends after the cursor, the available seconds are `window_end - max(window_start, cursor)`. Subtract from `seconds` until it reaches zero, then return the instant at which that happened.
4. Add a safety stop: give up after 3660 days with error `business_deadline_unreachable`.

If `working_hours` is empty, raise `business_calendar_empty` when the SLA is armed.

**S-19. Escalation model change.** `Escalation` gains:
- `level: int` (default 1, minimum 1). Levels within one state are unique.
- `after_seconds: int` (default 0, minimum 0). The escalation fires at `sla_breach.due + after_seconds`.
- `repeat: bool` (default false). When true, it fires again every `cooldown_seconds`, and the default `cooldown_seconds` is 600.
- Trigger kinds: `sla_warn`, `sla_breach`, `manual`. `manual` is fired only through the API (S-22).

`EscalationAction.kind` is limited to `notify`, `reassign`, `fire_event`, `create_ops_task`. `raise_priority` from the summary plan is dropped (no consumer exists).

**S-20. Escalation runs.** Table `workflow_escalation_runs`: `id`, `tenant_id`, `instance_id`, `state`, `seq`, `escalation_id`, `run_no` (integer, starts at 1), `fired_at`. Unique `(instance_id, state, seq, escalation_id, run_no)`. A run is recorded before its actions are emitted, in the same transaction.

**S-21. Escalation execution.** `escalation_tick(now)` runs with the timer sweep. For every instance with an SLA timer that has fired (`sla_warn` or `sla_breach` event accepted), it computes due escalations for that state and seq in ascending `level` order: an escalation is due when `now >= breach_due + after_seconds` and the run count is zero (or, with `repeat`, the last run is at least `cooldown_seconds` old). Each due escalation writes one `wf.escalation.action` envelope per action, `dedupe_key = "esc:<instance_id>:<seq>:<escalation_id>:<run_no>:<action index>"`.

**S-22. Manual escalation.** `POST /instances/{instance_id}/escalations/{escalation_id}` runs the same path once, with `run_no` continuing from the last run, and requires `workflow.ops.act`.

**S-23. Action handlers.** `notify` calls `NotificationPort.send` with `template`, recipients from `role` (resolved with `RbacResolver.list_principals_with`, capped at 200). `reassign` changes the task assignee (M2) to the first candidate. `fire_event` fires `event` on the instance. `create_ops_task` calls `TaskTrackerPort.create_task`.

**S-24. SLA check compatibility.** `check_sla_breaches` in `python/flowforge-core/src/flowforge/engine/sla_scheduler.py` keeps its signature and behaviour. It is marked deprecated in its docstring and delegates to the new timer path when called through the scheduler package.

**S-25. Scheduler metrics.** Emitted through `MetricsPort`:
- `flowforge_schedule_lag_seconds` (histogram): `now - fire_at` at firing.
- `flowforge_schedule_misfire_total` (counter, label `policy`).
- `flowforge_schedule_duplicate_suppressed_total` (counter): fires whose instance already existed.
- `flowforge_timer_lag_seconds` (histogram).

**S-26. Flag.** `scheduler.enabled` (default false) gates the sweeps. Arming and cancelling still happen, so turning the flag on needs no data migration.

## Human task inbox (M2)

**T-01. Two task concepts, kept apart.** `workflow_tasks` and `TaskTrackerPort` hold ops notes (one-method hook, unchanged). Human work items use the new table `human_tasks` and a new core port, `TaskInboxPort`, defined in M2. The summary plan's description of `TaskTrackerPort` as a task model was wrong, and `docs/sota-research.md` is corrected in M0.

**T-02. Table `human_tasks`:**

| column | type | notes |
|---|---|---|
| id | string(36) pk | UUID7 |
| tenant_id | string(64) | indexed |
| instance_id | string(36) | indexed |
| def_key | string(255) | |
| state | string(128) | manual_review state name |
| seq | integer | instance seq at creation |
| title | string(255) | default: state name |
| form_spec_id | string(128) null | |
| allowed_events | jsonb | list of event names the state can complete with |
| form_values | jsonb | prefill, default `{}` |
| status | string(16) | `open`, `claimed`, `completed`, `cancelled` |
| assignee_id | string(128) null | |
| priority | integer | default 0, range -10 to 10 |
| due_at | timestamptz null | from the state SLA, if any |
| candidates_truncated | boolean | default false |
| version | integer | default 0, optimistic concurrency |
| completed_by, completion_event | string null | |
| completion_payload | jsonb null | |
| created_at, claimed_at, completed_at, updated_at | timestamptz | |

Unique `(instance_id, state, seq)` makes creation idempotent. Index `(tenant_id, status, due_at, id)` for the inbox list, and `(tenant_id, assignee_id, status)`.

**T-03. Candidates table `human_task_candidates`:** `task_id`, `tenant_id`, `principal_id`, primary key `(task_id, principal_id)`. Filled at creation from `RbacResolver.list_principals_with(workflow.task.claim, scope)`. At most 500 rows. If there are more, store the first 500 by principal id and set `candidates_truncated = true`, and write audit `task.candidates_truncated`.

**T-04. Creation.** The engine emits `wf.human_task.create` when it enters a `manual_review` state, in Phase 2. Body: `{instance_id, tenant_id, def_key, state, seq, form_spec_id, allowed_events, due_at, title}`. `allowed_events` is the event name of every outgoing transition from that state. `dedupe_key = "htask:<instance_id>:<seq>:<state>"`. The handler inserts the row and the candidates in one transaction, and writes audit `task.created`.

**T-05. Claim.** `POST /tasks/{id}/claim` runs:

```sql
UPDATE human_tasks
SET status = 'claimed', assignee_id = :p, claimed_at = :now,
    version = version + 1, updated_at = :now
WHERE id = :id AND tenant_id = :t AND status = 'open' AND version = :v
```

Rowcount 0 returns 409 `"task is no longer open"`. Before the update, the caller must be in `human_task_candidates` for the task and must pass `RbacResolver.has_permission(workflow.task.claim)`; otherwise 403. Exactly one of two concurrent claims wins. Audit `task.claimed`.

**T-06. Release.** Only the assignee may release. Sets `status = open`, `assignee_id = null`, increments `version`. Audit `task.released`.

**T-07. Reassign.** Needs `workflow.task.reassign`. The new assignee must be a candidate. Audit `task.reassigned` with from and to.

**T-08. Delegate.** The assignee delegates to another principal with `until`. Table `human_task_delegations`: `id`, `task_id`, `from_principal`, `to_principal`, `until`, `created_at`. The delegate may complete the task while `until` is in the future. Delegation does not use `AccessGrantPort` (that port is optional and tuple-based, which does not fit a time-boxed task). Audit `task.delegated`.

**T-09. Complete.** `POST /tasks/{id}/complete` with `{decision, values}`:
1. Load the task in the caller's tenant. Not found returns 404.
2. The caller must be the assignee or an active delegate. Otherwise 403.
3. Status must be `claimed`. Otherwise 409.
4. `decision` must be in `allowed_events`. Otherwise 422.
5. Validate `values` with `validate_form_values` (T-11). Any errors return 422 with the list.
6. In one transaction: set `status = completed`, `completed_by`, `completion_event = decision`, `completion_payload = values`, `completed_at`, increment `version`; then fire the instance event `decision` with payload `values` and `idempotency_key = "task:<id>:complete"`.
7. If the fire is blocked or raises, roll the transaction back and return 409 with the reason.

Audit `task.completed`.

**T-10. Cancel.** Runs when the instance leaves the state by any other route (the engine emits `wf.human_task.cancel` on state exit, dedupe `htask-cancel:<instance_id>:<seq>:<state>`). Sets `status = cancelled`. Audit `task.cancelled`.

**T-11. Form validation.** New module `python/flowforge-core/src/flowforge/dsl/form_validation.py` with:

```python
@dataclass(frozen=True)
class FieldError:
    field: str
    code: str
    message: str

def validate_form_values(spec: FormSpec, values: dict[str, Any]) -> list[FieldError]: ...
```

Rules, by `Field.kind`:
- Every field: `required: true` with a missing key, `None`, or an empty string gives `required`.
- Keys not in the spec give `unknown_field`.
- `text`: must be a string. `validation.min_length`, `validation.max_length`, `validation.pattern` (Python `re.fullmatch`) apply.
- `number`: int or float, not bool. `validation.min` and `validation.max` apply.
- `money`: an object `{"amount": "<decimal string>", "currency": "<ISO 4217 three letters>"}`. Amount matches `^-?\d+(\.\d{1,4})?$`.
- `date`: `YYYY-MM-DD` parsed with `date.fromisoformat`.
- `datetime`: ISO 8601 with an offset, parsed with `datetime.fromisoformat` and rejected if naive.
- `enum`: string equal to one `options[].v`.
- `boolean`: bool.
- `party_ref`, `document_ref`: non-empty string.
- `email`: pattern `^[^@\s]+@[^@\s]+\.[^@\s]+$`.
- `phone`: the renderer's pattern `^[+0-9 ()-]{4,}$`. Keep it identical to `js/flowforge-renderer/src/validators/ajv.ts` for cross-runtime parity. Add a fixture row to `tests/cross_runtime/fixtures/` so both runtimes agree.
- `address`: object with required string keys `line1`, `city`, and `country` (two uppercase letters).
- `textarea`: same rules as `text`.
- `signature`: a `data:image/png;base64,` string no larger than 200 KB decoded. Anything else gives `format`.
- `file`: a `document_ref` string (an id of an uploaded document). It is not a byte payload.
- `lookup`: a non-empty string key. The host resolves the key; core does not check it exists.

Error codes: `required`, `unknown_field`, `type`, `min`, `max`, `min_length`, `max_length`, `pattern`, `enum`, `format`.

**T-12. Inbox list.** `GET /tasks?scope=mine|group|all&status=open|claimed|completed&limit=1..100&cursor=`. Default `scope=group`, `status=open`, `limit=50`. Ordered by `(due_at NULLS LAST, priority DESC, id)`. `cursor` is the base64url of the last row's `(due_at, priority, id)`. `group` means rows where the caller is a candidate. `all` needs `workflow.task.reassign`.

**T-13. Live updates.** Task events go through the existing `WorkflowEventsHub` (`python/flowforge-fastapi/src/flowforge_fastapi/ws.py`) on topic `tasks:<tenant_id>` with types `task.created`, `task.claimed`, `task.released`, `task.reassigned`, `task.completed`, `task.cancelled`, each carrying `id`, `status`, `version`.

**T-14. Flag.** `tasks.enabled` (default false).

## Sub-workflows (M3)

**W-01. Scope cut.** `map-of-children` (a `parallel_map` whose body is a subworkflow) is out of scope for this plan. It is a follow-on, listed in M3's "not in scope".

**W-02. Table `workflow_instance_links`:** `id`, `tenant_id`, `parent_instance_id` (indexed), `child_instance_id` (unique), `parent_state`, `child_def_key`, `child_def_version` (pinned, see W-04), `status` (`running`, `completed`, `failed`, `cancelled`, `timed_out`), `close_policy`, `depth` (integer), `result` (jsonb null), `created_at`, `closed_at` null.

**W-03. Input and output mapping.** `State` gains:
- `subworkflow_input: dict[str, str]`: child context key to dot-path in the parent context. Default `{}`.
- `subworkflow_output: dict[str, str]`: parent context key to dot-path in the child context. Default `{}`.

Both are validated at load: each path must start with `context.` and be a valid dot-path. The engine applies input when it spawns and output when the child completes.

**W-04. Version pin.** At spawn, the child is pinned to the latest published version of `subworkflow_key` and that version is stored in `child_def_version`. Later publishes do not change a running child.

**W-05. Close policy.** `State.subworkflow_close` is `terminate`, `abandon`, or `request_cancel`, default `request_cancel`. It applies when the parent leaves the state while the child is running. `terminate` sets the child to `cancelled` with reason `parent_closed`. `abandon` leaves it running and sets the link to `abandoned` in audit only. `request_cancel` fires `parent_cancelled` on the child.

**W-06. Failure.** When a child reaches `terminal_fail`, the host fires `subworkflow_failed` on the parent. When it reaches `terminal_success`, the host fires `subworkflow_complete` (existing). If the parent has no transition for the event, the fire is blocked and recorded (existing behaviour). Compensation runs only if the transition declares `compensate` effects. There is no automatic compensation.

**W-07. Depth.** Maximum depth is 5. The root instance has depth 0. A spawn whose depth would exceed 5 fires `subworkflow_failed` on the parent with reason `depth_exceeded`, and creates no child. The DSL validator also rejects a `subworkflow` state inside a def whose `subworkflow_key` chain is known to be cyclic (direct self-reference only).

**W-08. Timeout.** `State.subworkflow_timeout_seconds: int | None` (minimum 1). When set, entering the state arms a `subworkflow_timeout` timer (M1 S-11, kind `subworkflow_timeout`, event `subworkflow_timeout`). When it fires and the child is still running, the close policy applies and the parent fires `subworkflow_timeout` (the parent's transition takes it).

**W-09. Tenant and principal.** The child always has the parent's `tenant_id`. The principal that caused the spawn is recorded on the link and passed to the child's first fire as `principal`. RBAC is evaluated by the child's own transitions.

**W-10. Tree API.** `GET /instances/{id}/children?depth=1..5` returns `{instance_id, def_key, state, status, children: [...]}`, depth-limited. Requires `workflow.overview.read`.

**W-11. Designer.** The subworkflow node shows the child key and a version. Its property panel has a definition picker (from `GET /defs`), an input and output mapping editor (two lists of key and path rows), a close-policy select, and an optional timeout field. A "Open child" action opens the child's definition in the designer.

**W-12. Flag.** `subworkflows.enabled` (default true, because the existing spawn path is already on).

## Modeller (M4)

**M-01. Palette.** The palette shows every engine state kind as a state item. The designer's `WorkflowStateKind` in `js/flowforge-designer/src/types.ts` has 9 members today (it lacks `parallel_map` and `hibernate`). M4 adds those two, so the palette has the engine's 11. Plus transition, gate and note. Each item has a keyboard label.

**M-02. Node grid.** Positions snap to a 20 px grid. Drop position is `screenToFlowPosition` rounded to the grid.

**M-03. Splice.** Dropping a state node within 24 px of an edge's midpoint replaces the edge `A to B` with `A to N` and `N to B`. The original transition id is kept on `A to N`, and `N to B` gets a new id (`nextTransitionId`). Undo restores the single edge.

**M-04. Connect rules.** A connection is refused, with a message in the status bar, when it would:
- create a self-loop, unless the source is `manual_review`;
- duplicate an existing `(from, event)` pair;
- leave a terminal state;
- give a `parallel_fork` fewer than 2 outgoing transitions after saving (checked on save, shown as a warning while editing);
- give a `parallel_join` fewer than 2 incoming (warning).

**M-05. Kind-specific requirements (validation errors).** `timer` needs `timer_seconds` at least 1. `subworkflow` needs `subworkflow_key`. `signal_wait` needs `signal_name`. `manual_review` with `form_spec_id` must reference an existing form. Each error is shown as a node badge and in the validation panel.

**M-06. Keyboard alternatives (WCAG 2.2 SC 2.5.7).** Every drag action has a keyboard path:
- Add: focus the palette item and press Enter; the node appears at the canvas centre, or next to the selected node.
- Move: with a node selected, arrow keys move it 20 px; Shift plus arrow moves it 100 px.
- Connect: select a source node, press `C`, then arrow or Tab to a target, then Enter. Escape cancels.
- Splice: select an edge, press `S`, choose a palette item, press Enter.

A help panel lists these. Each has a test.

**M-07. Tidy.** The "Tidy" command reuses `layoutFlowchart` and moves nodes to their layout positions. It is one undoable step.

**M-08. Align and distribute.** Align left, right, top, bottom, centre-horizontal, centre-vertical, and distribute horizontally or vertically, on two or more selected nodes. Each is one undo step. Keyboard shortcuts appear in the command palette.

**M-09. Copy and paste.** Cmd or Ctrl plus C and V duplicate the selection with new ids (UUID-based, prefixed by the state id prefix) and offset 40 px. Edges whose both ends are selected are copied.

**M-10. Minimap.** The `MiniMap` component from `reactflow` is shown in the canvas corner.

**M-11. Swimlanes.** `State.swimlane` groups nodes. Each lane is a background band labelled with its name, with lanes ordered by first appearance in `states`. Nodes without a lane sit in an unnamed band at the bottom.

**M-12. Collapse.** A subworkflow node has a collapse toggle showing only the child key and version. Collapsed state is view-only (not in undo history).

**M-13. BPMN subset.** Import and export of these elements only:
- `startEvent` maps to the initial state.
- `endEvent` maps to `terminal_success`, or `terminal_fail` when it has an error event definition.
- `userTask` maps to `manual_review`.
- `serviceTask` maps to `automatic`.
- `exclusiveGateway` is a state of kind `automatic` with one outgoing transition per `sequenceFlow`, each with its `conditionExpression` as a guard.
- `parallelGateway` maps to `parallel_fork` or `parallel_join` by its incoming and outgoing counts.
- `intermediateCatchEvent` with `timerEventDefinition` maps to `timer` with `timer_seconds` from `timeDuration` (`PT<n>S` form only).
- `callActivity` maps to `subworkflow`.
- `sequenceFlow` maps to a transition.

Import uses the browser `DOMParser` (no new dependency; jsdom provides it in tests). Export writes the same elements. Anything else is listed in a fidelity report with its element name and id, and is dropped. The report is shown before import completes.

**M-14. Overlay.** Validation errors appear as node badges. The simulation trace (`simulate` output) highlights visited nodes and the taken edges in order, with step numbers.

**M-15. Designer dialect.** The designer model stays as `types.ts`. The adapter in M0 (A-series below) converts to and from the engine DSL. The designer gains `parallel_map`, `hibernate`, `timer_seconds`, `subworkflow_key`, `signal_name`, `subworkflow_input`, `subworkflow_output`, `subworkflow_close`, `subworkflow_timeout_seconds`, `sla.clock`, `sla.calendar_key`, `triggers`, and escalation `level`, `after_seconds`, `repeat`.

## Adapter (M0)

**A-01. Duration mapping.** The designer's `sla.due_in` is an ISO 8601 duration. Accepted forms: `PT<n>S`, `PT<n>M`, `PT<n>H`, `P<n>D`, and combinations of `H`, `M`, `S` in that order. Anything else is an error. The engine value is `breach_seconds`. Canonical output is always `PT<seconds>S`.

**A-02. Round-trip property (corrected).** The summary plan said `toDsl(fromDsl(x))` is byte-stable. That is wrong: `PT24H` becomes `PT86400S`. The corrected property is idempotence: `toDsl(fromDsl(toDsl(x))) == toDsl(x)` for every fixture under `examples/*/` (the JTBD bundles) and for every designer sample. Test name: `dsl_adapter_idempotent`.

**A-03. Escalation mapping.** The designer's per-state `escalation` maps to workflow-level `escalations`, one per designer policy, with trigger `{kind: "sla_breach", state: <state>}`. The reverse mapping is defined only for escalations whose trigger is `sla_breach`; other engine escalations are preserved in an `engineOnly` list on the workflow and written back unchanged.

**A-04. Field names.** `from` maps to `from_state`, `to` to `to_state`. Everything else keeps its name.

**A-05. Unknown fields.** The adapter keeps unknown engine fields in an `extensions` object so that a round trip never drops data.

## Operations console and dashboard (M5)

**O-01. Package.** New workspace package `js/flowforge-ops-console` named `@flowforge/ops-console`, added to `js/pnpm-workspace.yaml`. It depends on `react` and `@flowforge/runtime-client` (package `flowforge-runtime-client`). It does not depend on `reactflow`.

**O-02. Rollup table `workflow_metrics_rollup`:** `tenant_id`, `bucket_start` (hour, UTC), `def_key`, `state`, `entered_count`, `exited_count`, `dwell_seconds_sum`, `dwell_seconds_count`, `breach_count`, `failure_count`. Primary key `(tenant_id, bucket_start, def_key, state)`.

**O-03. Rollup job.** Every 5 minutes, recompute the last two buckets from `workflow_events` with an upsert. Idempotent. A bucket older than two hours is final and is not recomputed.

**O-04. Stuck detection.** An instance is stuck when it is non-terminal and `now - updated_at` exceeds `max(86400, 2 * p90_dwell)` for its `(def_key, state)`, where `p90_dwell` comes from the last 7 days of rollups (the 90th percentile of `dwell_seconds_sum / dwell_seconds_count` per bucket). Endpoint: `GET /ops/stuck?limit=100`.

**O-05. Overview.** `GET /api/overview` keeps its current shape. Its counts come from `workflow_instances` with the index on `(tenant_id, terminal, state)` and the last 24 hours of rollups. Target p95 under 200 ms with 1 million instances (benchmark in M5 acceptance).

**O-06. Live updates.** The client subscribes to the existing state-change stream (`realtime.py`, `wf.state_changed`, each message carries `seq`). Per instance it stores the last `seq`. On reconnect it fetches `GET /instances/{id}/events?since_seq=<n>` and drops any message with `seq <= n` already seen. Reconnect backoff: 1, 2, 4, 8, 16, 30 seconds, then 30 seconds.

**O-07. Operator actions.** Each is `POST /ops/...`, requires `workflow.ops.act`, takes an `Idempotency-Key` header, and writes audit `ops.<action>`:

| action | rule |
|---|---|
| `retry-dispatch` | outbox rows with status `in_flight` whose `updated_at` is more than 300 seconds old become `pending` and get `updated_at = now`. Only those rows. The outbox has four statuses: `pending`, `in_flight`, `dispatched`, `dead` (`python/flowforge-outbox-pg/src/flowforge_outbox_pg/worker.py`, `OutboxStatus`). There is no `failed` status. |
| `replay-snapshot` | read only. Returns the snapshot and the current state as a diff. Never writes. |
| `force-transition` | body `{to_state, reason}`, `reason` at least 10 characters. Instance must be non-terminal and `to_state` must exist. Sets the state, emits `wf.state_changed`, runs no effects. Writes audit with `reason`. |
| `suspend` | inserts a row in `workflow_instance_quarantine` with `reason = "ops_suspend"`. Fires are refused while a row is uncleared. |
| `resume` | sets `cleared_at` on the quarantine row. |
| `cancel` | fires event `cancel` through the normal engine path. If no transition matches, returns 409. |
| `edit-context` | body is a JSON Patch (RFC 6902) on `context`, with a dry-run diff returned first when `dry_run=true`. Writes audit with before and after SHA-256 of `context`. |
| `requeue-dead` | outbox rows with status `dead` become `pending` and get `updated_at = now`. Only for `dead`. |
| `release-quarantine` | sets `cleared_at`. |

**O-08. Bulk.** `POST /ops/bulk/{action}` accepts up to 500 instance ids. `dry_run=true` returns the plan and a `plan_token` (SHA-256 of the sorted ids and the action). Applying requires the same `plan_token`. Each instance runs as its own action, so one failure does not roll back the others; the response lists per-instance results.

**O-09. Roles.** `executive` has `workflow.overview.read`. `manager` adds `workflow.tasks.read` and `workflow.task.reassign`. `operator` adds `workflow.ops.act`. The UI hides controls a role lacks; the API enforces the same rules (the UI is not a security boundary).

**O-10. Views.** Overview (executive), Tasks (manager), Instances and Stuck (operator), Instance detail with the Summary, Process, and Instance drill-down. Summary shows counts, Process shows states with dwell and breach rates, Instance shows events and the current state with its timers.

**O-11. Designer embed.** The designer's Overview tab renders `OverviewSummary` from `@flowforge/ops-console` when the host passes the `runtime` prop. The existing `RuntimeOverview` stays as a fallback.

**O-12. Flag.** `ops.enabled` (default false) gates the `/ops/*` routes.

## AI design assist (M6)

**AI-01. Port.** `AiPort` in `python/flowforge-core/src/flowforge/ports/ai.py`:

```python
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

class AiPort(Protocol):
    async def complete(self, request: AiRequest) -> AiResult: ...
```

**AI-02. Providers.** Package `python/flowforge-ai` (new, strategic). Two providers:
- `anthropic`: `POST https://api.anthropic.com/v1/messages`, header `x-api-key` from `ANTHROPIC_API_KEY`, `anthropic-version: 2023-06-01`.
- `openai_compatible`: `POST <base_url>/chat/completions`, bearer key from `FLOWFORGE_AI_API_KEY`, base URL from `FLOWFORGE_AI_BASE_URL` (for LiteLLM, the base URL is set by the host).

Default model: the value of `FLOWFORGE_AI_MODEL`, default `claude-sonnet-5-5`.

**AI-03. Draft endpoint.** `POST /designer/ai/draft` with `{description: str (10 to 4000 chars), def_key?: str}` returns `{proposal, model, prompt_sha256, validation: {errors, warnings}}`. Nothing is persisted. Requires `workflow.ai.use`, and the tenant must have `ai.enabled` (AI-08).

**AI-04. Proposal validation.** The model's text must be JSON matching the DSL schema. Parse with `json.loads`, then validate with `WorkflowDef.model_validate`. Any failure returns the errors in `validation.errors` and the raw text is not used. A single retry is allowed with the error text appended to the prompt. Then `validateWorkflow` (JS) and the deterministic lint (AI-05) run in the designer, not on the server.

**AI-05. Lint rules (deterministic, no LLM).** Each rule returns `{rule, severity, state or transition id, message, fix}`, where `fix` is a diff the designer can apply:
- `unreachable_state`: no path from the initial state. Fix: remove the state.
- `no_error_path`: a `manual_review` or `automatic` state with no outgoing transition on a failure-like event (`reject`, `fail`, `error`). Fix: add a transition to a `terminal_fail` state, creating one if missing.
- `sla_missing`: a `manual_review` state with a form and no `sla`. Severity `info`.
- `escalation_missing`: a state with `sla` and no escalation. Severity `info`.
- `dead_end`: non-terminal state with no outgoing transitions. Severity `error`.

**AI-06. Provenance.** The `ai-draft` command (`flowforge jtbd ai-draft`, registered in `python/flowforge-cli/src/flowforge_cli/commands/jtbd_ai_draft.py`) records `provenance: {model, prompt_sha256, generated_at}` in the bundle spec. Generated code does not include provenance, so the byte-identical regen check (`scripts/check_all.sh` step 8) is unaffected. Test: regenerate twice with provenance present, assert identical output.

**AI-07. Prompt.** The prompt template is stored in `python/flowforge-ai/src/flowforge_ai/prompts/workflow_draft.md` and versioned by its SHA-256. The system prompt says the model must return one JSON object and nothing else.

**AI-08. Enablement.** `ai.enabled` (settings, per tenant, default false). `workflow.ai.enable` is needed to change it. The kill switch is the same setting: setting it false refuses all AI calls immediately.

**AI-10. Existing SDK call.** `python/flowforge-cli/src/flowforge_cli/commands/jtbd_ai_draft.py` already calls the `anthropic` SDK directly (it asks the user to install `flowforge-jtbd[claude]`). M6 moves that call onto `AiPort` so budget, allow-list, redaction, and audit apply to every model call. The command's flags and output format do not change.

**AI-09. Tests.** Real HTTP through `pytest-httpserver` serving canned provider responses. Those responses are the only mocked piece (the LLM). Tests cover: valid proposal, invalid JSON, schema-invalid JSON, one retry, provider 500 with no retry, timeout, and disabled tenant.

## AI execution (M7)

**AX-01. Effect.** `EffectKind` gains `ai_call`. `Effect` gains `ai: AiCallSpec | None`:

```python
class AiCallSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = None            # default: FLOWFORGE_AI_MODEL
    prompt_template: str                 # {{name}} placeholders
    inputs: dict[str, str]               # name -> context dot-path
    output_schema: dict[str, Any]        # JSON Schema, validated on result
    max_tokens: int = Field(1024, ge=1, le=8192)
    max_cost_usd: float = Field(0.50, gt=0, le=50)
    timeout_seconds: int = Field(60, ge=1, le=300)
    retries: int = Field(2, ge=0, le=3)
    review: bool = False
```

Validation: every `{{name}}` in `prompt_template` is in `inputs`; `output_schema` is a valid JSON Schema (checked with `jsonschema.Draft202012Validator.check_schema`).

**AX-02. Flow.** Entering a state with an `ai_call` effect is a transition that emits `wf.ai.call`. The instance then waits. The state's outgoing transitions are on `ai_result` and `ai_failed`. A review state (AX-06) also has its decision events. No other event moves the instance out of the state. Body: `{call_id, tenant_id, instance_id, seq, state, spec, rendered_inputs_sha256}`. `call_id` is UUID7 generated in Phase 2 and stored on the instance context as `__ai__.<state>.call_id`. `dedupe_key = "ai:<instance_id>:<seq>:<state>"`.

**AX-03. Worker.** `ai_call_worker` consumes `wf.ai.call`:
1. Check `ai.enabled` for the tenant. If off: status `refused`, fire `ai_failed` with `reason = "disabled"`.
2. Check the model is in `ai.model_allow_list` (settings list, default `["claude-sonnet-5-5"]`). If not: `refused`, `reason = "model_not_allowed"`.
3. Estimate cost: `input_tokens_estimate = len(rendered) / 4`, `output = max_tokens`, priced from `ai.pricing` (settings map `model -> {input_per_mtok, output_per_mtok}` in USD). If estimate exceeds `max_cost_usd`: `refused`, `reason = "cost_cap"`.
4. Check monthly budget: sum of `cost_usd` for the tenant in the current UTC month from `ai_calls` plus the estimate must not exceed `ai.budget_usd_month` (settings, default 0 meaning no budget, which refuses). Otherwise `refused`, `reason = "budget"`.
5. Call `AiPort.complete` with `timeout_seconds`. Transient errors (timeout, HTTP 429, HTTP 5xx) are retried up to `retries` with delay `min(30, 2 ** attempt)` seconds. Other HTTP errors fail immediately.
6. Parse the text as JSON and validate against `output_schema`. A failure is a final failure (`reason = "schema_mismatch"`), not retried.
7. Record the `ai_calls` row and fire the event.

**AX-04. Table `ai_calls`:** `id` (call_id), `tenant_id`, `instance_id`, `seq`, `state`, `model`, `status` (`succeeded`, `failed`, `refused`), `reason`, `prompt_sha256`, `rendered_prompt` (text), `output` (jsonb null), `input_tokens`, `output_tokens`, `cost_usd` (numeric(12,6)), `attempts`, `created_at`, `completed_at`. Index `(tenant_id, created_at)` for budget sums.

**AX-05. Result event.** Success fires `ai_result` with payload `{call_id, output}` and `idempotency_key = "ai:<call_id>:result"`. Any refusal or final failure fires `ai_failed` with `{call_id, reason}` under `"ai:<call_id>:failed"`. The transition the workflow defines decides what happens next. If the state has `on_error` semantics in the summary plan, they are expressed as the `ai_failed` transition.

**AX-06. Review gate.** When `review: true`, a successful call does not fire `ai_result` straight away. Instead step 7 emits `wf.human_task.create` (M2) with `form_values` set to the model output and `allowed_events` set to the state's outgoing events. The instance then waits for the reviewer. A reviewer decision fires one of those outgoing events through the normal task completion path (T-09). A refusal or final failure still fires `ai_failed`, so the review gate never blocks on a broken call. Review states therefore have two kinds of outgoing event: `ai_failed`, and the decision events.

**AX-07. Replay.** The simulator (`js/flowforge-designer/src/simulation.ts` and the Python engine's `replay.py`) accepts `recorded_ai: {<call_id or state>: {output}}`. When a state with an `ai_call` is reached, the recorded output produces `ai_result` without calling a provider. A missing recording produces `ai_failed` with `reason = "no_recording"`. Both runtimes have the same rule and a shared fixture in `tests/cross_runtime/fixtures/`.

**AX-08. Pricing and budget defaults.** `ai.budget_usd_month` defaults to 0 (no calls until a tenant sets a budget). `ai.pricing` has no default; a missing model is `refused` with `reason = "unpriced_model"`.

**AX-09. Redaction.** Before rendering, inputs whose path is in `ai.redact_paths` (settings list of context dot-paths) or whose field has `pii: true` in a form spec are replaced by `"[redacted]"`. The redaction list is applied to the stored `rendered_prompt` as well. Default list is empty; the host sets it.

**AX-10. Storage of prompts and outputs.** Stored in plain JSON columns, protected by the database's own encryption at rest. There is no application-level encryption in v1. This is a decision; the summary plan's "optionally encrypted" is removed.

**AX-11. Metrics.** `flowforge_ai_calls_total{status,reason}`, `flowforge_ai_tokens_total{direction}`, `flowforge_ai_cost_usd_total`, `flowforge_ai_latency_seconds` (histogram).

**AX-12. Kill switch.** Setting `ai.enabled = false` refuses queued and new calls at step 1. The worker checks it per call.

**AX-13. Flag and scope cut.** `ai.enabled` (per tenant, default false). Agentic steps (`agent` state with tools) are out of scope for this plan and are a separate plan.

## Cross-cutting

**X-01. Conformance counts.** Every change to port count updates the number in `docs/flowforge-handbook.md` and the conformance test expectation.

**X-02. Documentation.** Each milestone ends with: `docs/` page updated, an example under `examples/` added or updated, and a CHANGELOG entry.

**X-03. Scope order.** M0 first. Then M1. Then M2 and M3, in either order. Then M4, which needs the node kinds from M1 to M3. Then M5, which needs M1 and M2. M6 defines `AiPort` and the provider package itself, so it needs only M0. M7 needs M2 (review gate) and the AX decisions. The order is also in `README.md`, and it replaces the summary plan's graph.
