# M1: Scheduling, timers, SLA, and escalation

Status: not started. Depends on: M0. Blocks: M2 (task due times), M3 (subworkflow timeouts), M5 (stuck detection).

Decision IDs (S-xx) are in `decisions.md`. Read them first. This file gives the code to write. Where a decision and this file appear to differ, the decision wins and this file is wrong. Report the conflict.

## Goal

Four things become real that are only described today:
1. Scheduled starts (`cron`, `interval`, `once`) from a durable table, safe under many workers.
2. Persisted timers, so a timer survives a restart and an SLA breach is found by an indexed query, not a host-supplied list.
3. Business-time SLAs.
4. Escalation ladders that run, with an audit trail of each run.

## Existing code this milestone touches

| Symbol | File | Change |
|---|---|---|
| `Sla`, `State`, `Escalation`, `EscalationAction`, `EscalationTrigger`, `WorkflowDef` | `python/flowforge-core/src/flowforge/dsl/workflow_def.py` | add fields (S-01, S-17, S-19) |
| `begin_timer`, `timer_due` | `python/flowforge-core/src/flowforge/engine/timers.py` | keep; the engine now also emits an arm envelope |
| `fire()` timer branch (`begin_timer(instance, _new_state_def)`, line 1026) | `python/flowforge-core/src/flowforge/engine/fire.py` | emit arm, cancel, pause, resume envelopes |
| `check_sla_breaches` | `python/flowforge-core/src/flowforge/engine/sla_scheduler.py` line 75 | keep signature; delegate (S-24) |
| `begin_hibernate`, `is_due_for_wake` | `python/flowforge-core/src/flowforge/engine/hibernate.py` | emit arm and pause envelopes |
| `OutboxEnvelope` and `wf.subworkflow.start` pattern | `fire.py` `_enter_subworkflow` | copy the pattern |
| `DrainWorker.run_once` | `python/flowforge-outbox-pg/src/flowforge_outbox_pg/worker.py` | register new handlers |
| `workflow_events`, `business_calendars`, `outbox` tables | `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/models.py` (lines 175, 303, 405) | read only; new models added |
| `MetricsPort`, `NotificationPort`, `RbacResolver`, `TaskTrackerPort` | `python/flowforge-core/src/flowforge/ports/` | use; no change |

New files:
- `python/flowforge-core/src/flowforge/engine/schedule.py` (pure)
- `python/flowforge-core/src/flowforge/engine/business_time.py` (pure)
- `python/flowforge-core/src/flowforge/engine/escalation.py` (pure planning; execution calls ports)
- `python/flowforge-scheduler/` (new package, I/O: sweeps, handlers)
- `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/schedule_models.py` (new models) or append to `models.py`. Use a new file to keep the diff reviewable.
- Alembic revision `r3_scheduler_timers.py`

## Work units

Each unit is one commit. Run its tests before committing. TDD order (project rule): write the failing test first, then the code.

### U1-1. DSL: triggers and new SLA and escalation fields

File: `python/flowforge-core/src/flowforge/dsl/workflow_def.py`. Schema file: `python/flowforge-core/src/flowforge/dsl/schema/workflow_def.schema.json` (edit by hand, G-10).

Replace the M0 placeholder `triggers: list[dict[str, Any]]` with:

```python
TriggerKind = Literal["cron", "interval", "once"]
MisfirePolicy = Literal["fire_once", "skip"]
SlaClock = Literal["calendar", "business"]
EscalationAction.kind: Literal["notify", "reassign", "fire_event", "create_ops_task"]

class Trigger(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = PField(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    kind: TriggerKind
    expr: str | None = None                     # cron only, five fields
    every_seconds: int | None = PField(default=None, ge=60, le=31536000)
    at: datetime | None = None                  # once only, must carry an offset
    timezone: str = "UTC"                       # IANA name
    misfire: MisfirePolicy = "fire_once"
    misfire_grace_seconds: int = PField(default=300, ge=0, le=86400)
    enabled: bool = True
    event: str = "scheduled"
    payload: dict[str, Any] = PField(default_factory=dict)

    @model_validator(mode="after")
    def _check_kind(self) -> Self: ...
```

`_check_kind` rules (raise `ValueError` with the message shown):
- `kind == "cron"`: `expr` set and `every_seconds` and `at` are None. Message: `cron trigger needs expr only`.
- `kind == "interval"`: `every_seconds` set, the other two None.
- `kind == "once"`: `at` set and `at.tzinfo` is not None, the other two None.
- `timezone` must load with `zoneinfo.ZoneInfo(timezone)`, else `ValueError("unknown timezone: <name>")`.
- For `cron`, `expr` must have exactly five space-separated fields. Full validation happens in `schedule.py` (U1-2), which the model calls.

`WorkflowDef.triggers: list[Trigger] = PField(default_factory=list)`, and a model validator rejects duplicate `id` values with `duplicate trigger id: <id>`.

`Sla` gains:

```python
clock: SlaClock = "calendar"
calendar_key: str | None = None

@model_validator(mode="after")
def _business_needs_calendar(self) -> Self:
    if self.clock == "business" and not self.calendar_key:
        raise ValueError("business clock needs calendar_key")
    return self
```

`Escalation` gains `level: int = PField(default=1, ge=1)`, `after_seconds: int = PField(default=0, ge=0)`, `repeat: bool = False`. `EscalationTrigger.kind` becomes `Literal["sla_warn", "sla_breach", "manual"]`.

Add a validator on `WorkflowDef`: for each state, escalations with the same `trigger.state` have unique `level` values, else `ValueError("duplicate escalation level <n> on state <s>")`.

Tests (`python/flowforge-core/tests/unit/test_dsl_m1_triggers.py`):

| name | input | expected |
|---|---|---|
| `cron_trigger_loads` | `{"id":"nightly","kind":"cron","expr":"0 2 * * *","timezone":"Europe/Berlin"}` | loads, `misfire == "fire_once"` |
| `cron_with_every_rejected` | kind cron, expr and every_seconds=3600 | ValidationError containing `cron trigger needs expr only` |
| `interval_below_minimum` | every_seconds=59 | ValidationError |
| `once_naive_rejected` | `at` = `2026-01-01T00:00:00` (no offset) | ValidationError |
| `bad_zone_rejected` | timezone `Mars/Olympus` | ValidationError `unknown timezone` |
| `duplicate_trigger_id` | two triggers with id `a` | ValidationError `duplicate trigger id: a` |
| `business_needs_calendar` | `Sla(clock="business")` | ValidationError `business clock needs calendar_key` |
| `escalation_action_closed` | `EscalationAction(kind="raise_priority")` | ValidationError |
| `duplicate_escalation_level` | two escalations on one state, both level 1 | ValidationError |

Then regenerate the JSON schema by hand to match: add `triggers`, `clock`, `calendar_key`, `level`, `after_seconds`, `repeat`, the closed action enum, and the new trigger kinds. Run `cd python/flowforge-core && uv run pytest tests/unit/test_dsl_schema_sync.py -q`. It must pass.

Commit: `feat(core): trigger, SLA clock, and escalation ladder fields`

### U1-2. Pure schedule evaluation

File: `python/flowforge-core/src/flowforge/engine/schedule.py`. No I/O. Imports `croniter`, `zoneinfo`, `datetime`.

Public API (exact signatures):

```python
def validate_trigger(trigger: Trigger) -> None: ...
    """Raises ValueError with a message if the cron expression does not parse."""

def first_fire_at(trigger: Trigger, *, now: datetime) -> datetime | None:
    """The first occurrence strictly after `now` (UTC). None for a `once` trigger already past."""

def next_fire_after(trigger: Trigger, *, after: datetime) -> datetime | None:
    """The next occurrence strictly after `after`. None when a `once` trigger has run."""

def preview(trigger: Trigger, *, now: datetime, count: int = 5) -> list[datetime]:
    """Next `count` occurrences after `now`, UTC. Backs POST .../triggers/preview (S-10)."""

def classify_misfire(trigger: Trigger, *, fire_at: datetime, now: datetime) -> Literal["fire", "fire_misfired", "skip"]:
    """See S-08. `fire` when on time, `fire_misfired` for a late fire under fire_once,
    `skip` for a late fire under skip."""
```

Rules:
- All returned datetimes are timezone-aware UTC.
- Cron: build `croniter(expr, after_local)` where `after_local = after.astimezone(ZoneInfo(tz))`. Take the returned local time and convert to UTC.
- DST (S-09): a local time that does not exist is moved forward by the gap length. Implement this as: if `local.replace(tzinfo=zone).utcoffset()` round-trips to a different wall clock, add the gap. A local time that occurs twice fires at `fold=0`. Tests below check both.
- Interval: `after + timedelta(seconds=every_seconds)`. First fire: `now + every_seconds`.
- Once: `at` if `at > now`, else None.

Named tests (`python/flowforge-core/tests/unit/test_schedule.py`). Times are real ISO strings.

| name | input | expected |
|---|---|---|
| `cron_daily_utc` | `0 2 * * *`, UTC, after `2026-03-01T00:00Z` | `2026-03-01T02:00Z` |
| `cron_strictly_after` | `0 2 * * *`, after exactly `2026-03-01T02:00Z` | `2026-03-02T02:00Z` |
| `cron_zone_berlin` | `0 2 * * *`, Europe/Berlin, after `2026-03-01T00:00Z` | `2026-03-01T01:00Z` (CET is UTC+1) |
| `dst_spring_gap` | `30 2 * * *`, Europe/Berlin, after `2026-03-28T12:00Z` | Local 02:30 does not exist on 2026-03-29 (clocks go from 02:00 CET to 03:00 CEST). The gap is 60 minutes, so the fire shifts forward to local 03:30 CEST = `2026-03-29T01:30Z` |
| `dst_fall_overlap` | `30 2 * * *`, Europe/Berlin, on `2026-10-25` | fires once, at fold=0 CEST = `2026-10-25T00:30Z` |
| `interval_adds_seconds` | every 3600, after `2026-03-01T00:00Z` | `2026-03-01T01:00Z` |
| `once_future` | at `2026-06-01T00:00+02:00`, now `2026-05-31T00:00Z` | `2026-05-31T22:00Z` |
| `once_past` | same, now after it | None |
| `preview_five` | daily cron, count 5 | 5 strictly increasing values, one per day |
| `misfire_on_time` | fire_at = now - 10s, grace 300 | `fire` |
| `misfire_late_fire_once` | lateness 600s, grace 300, policy fire_once | `fire_misfired` |
| `misfire_late_skip` | lateness 600s, grace 300, policy skip | `skip` |

Before you rely on the DST expectations, run them once and compare with the computed values. If a computed value disagrees with the table, correct the table and state the reason in the commit message. Do not change the code to match a wrong expectation.

Commit: `feat(core): pure schedule evaluation with DST rules`

### U1-3. Pure business-time deadline

File: `python/flowforge-core/src/flowforge/engine/business_time.py`.

```python
@dataclass(frozen=True)
class BusinessCalendarView:
    timezone: str
    working_hours: dict[int, list[tuple[time, time]]]   # weekday 0=Mon .. 6=Sun
    holidays: frozenset[date]

class BusinessCalendarEmpty(ValueError): ...
class BusinessDeadlineUnreachable(ValueError): ...

def business_deadline(start: datetime, seconds: int, calendar: BusinessCalendarView) -> datetime:
    """UTC instant when `seconds` of working time have elapsed after `start` (S-18)."""
```

Algorithm (from S-18, exact):
1. If `seconds == 0`, return `start`.
2. If no weekday has any window, raise `BusinessCalendarEmpty`.
3. `cursor = start.astimezone(ZoneInfo(calendar.timezone))`. Walk day by day (`d = cursor.date()`, then `d + 1`):
   - if `d in calendar.holidays`, skip.
   - for each window `(ws, we)` in `working_hours[d.weekday()]` sorted by start:
     - `wstart = datetime.combine(d, ws, tzinfo=zone)`, `wend = datetime.combine(d, we, tzinfo=zone)`.
     - skip if `wend <= cursor`.
     - `begin = max(wstart, cursor)`; `avail = int((wend - begin).total_seconds())`.
     - if `avail >= seconds`: return `(begin + timedelta(seconds=seconds)).astimezone(UTC)`.
     - else `seconds -= avail`; `cursor = wend`.
4. Stop after 3660 days from `start`, raise `BusinessDeadlineUnreachable`.

Tests (`python/flowforge-core/tests/unit/test_business_time.py`), calendar Mon to Fri 09:00 to 17:00 Europe/London, no holidays:

| name | start (UTC) | seconds | expected (UTC) |
|---|---|---|---|
| `zero_seconds` | `2026-06-01T10:00Z` (Mon) | 0 | `2026-06-01T10:00Z` |
| `within_day` | `2026-06-01T10:00Z` (Mon, 11:00 BST) | 3600 | `2026-06-01T11:00Z` (12:00 BST) |
| `spills_to_next_day` | `2026-06-01T16:00Z` (Mon, 17:00 BST, after close) | 3600 | `2026-06-02T09:00Z` (Tue 09:00 BST is 08:00Z, plus 1h of work) |
| `skips_weekend` | `2026-06-05T16:00Z` (Fri, 17:00 BST, after close) | 7200 | `2026-06-08T10:00Z` (Mon 09:00 BST is 08:00Z, plus 2h) |
| `skips_holiday` | `2026-06-01T16:00Z` (Mon, after close), holiday `2026-06-02` | 3600 | `2026-06-03T09:00Z` (Tue skipped; Wed 09:00 BST is 08:00Z, plus 1h) |
| `empty_calendar` | working_hours `{}` | any | `BusinessCalendarEmpty` |

Each expected value above was worked out by hand from the algorithm. Before you commit, run the tests. If a test disagrees with the table, check the arithmetic against the algorithm first. Correct whichever is wrong and say why in the commit message. Do not change the code to fit a table value.

Commit: `feat(core): business-time deadline over a working calendar`

### U1-4. Escalation planning (pure)

File: `python/flowforge-core/src/flowforge/engine/escalation.py`.

```python
@dataclass(frozen=True)
class EscalationRunRecord:
    escalation_id: str
    run_no: int
    fired_at: datetime

@dataclass(frozen=True)
class PlannedRun:
    escalation_id: str
    run_no: int
    actions: list[EscalationAction]

def plan_escalations(
    escalations: list[Escalation],         # for one state, ordered by level
    *,
    trigger_kind: Literal["sla_warn", "sla_breach", "manual"],
    breach_due_at: datetime,
    now: datetime,
    runs: list[EscalationRunRecord],       # prior runs for this (instance, state, seq)
) -> list[PlannedRun]: ...
```

Rules:
- Consider only escalations whose `trigger.kind == trigger_kind`. For `manual`, `after_seconds` is ignored and the planner returns exactly one run per manual call.
- For a non-manual trigger, an escalation is due when `now >= breach_due_at + timedelta(seconds=after_seconds)`.
- An escalation with no prior run is due (run_no 1).
- With `repeat=False` and a prior run exists: not due.
- With `repeat=True` and prior runs: due when `now - last.fired_at >= cooldown_seconds`, and `run_no = last.run_no + 1`.
- Output is in ascending `level`. Escalations that are not due are omitted.

Tests (`python/flowforge-core/tests/unit/test_escalation_plan.py`):
1. `ladder_level_one_then_two`: levels 1 (after 0) and 2 (after 3600). At `due+0`, returns level 1 only. At `due+3600`, returns level 2 only, run_no 1.
2. `no_repeat_once`: a prior run exists for level 1, `repeat=False`, now far later: returns empty.
3. `repeat_respects_cooldown`: `repeat=True`, cooldown 600, last run 300s ago: empty. Last run 600s ago: returns run_no = last + 1.
4. `manual_ignores_after`: manual trigger, `after_seconds=9999`, no prior runs: returns one run with run_no 1.
5. `wrong_trigger_kind_skipped`: escalation on `sla_warn` is not planned for `sla_breach`.

Commit: `feat(core): escalation ladder planning`

### U1-5. Persistence: Alembic revision and models

File: `python/flowforge-sqlalchemy/src/flowforge_sqlalchemy/alembic_bundle/versions/r3_scheduler_timers.py`. Confirm `r3` is the next number with `ls` first. The existing heads are `r1_initial` and `r2_workflow_tasks`.

DDL, Alembic form. Use `op.create_table` and the existing `JsonB()` and `UuidStr()` types from `models.py`. Do not write raw SQL strings except for the partial indexes.

Tables (from S-04, S-11, S-20):

`workflow_schedules`: columns as in S-04. Unique `(tenant_id, def_key, trigger_id)`. Index `ix_schedules_due` on `(enabled, next_fire_at)`.

`workflow_timers`: columns as in S-11. Unique `(instance_id, state, kind, seq)`. Index `ix_timers_due` on `(status, due_at)`.

`workflow_escalation_runs`: columns as in S-20. Unique `(instance_id, state, seq, escalation_id, run_no)`.

`workflow_schedule_fires`: `id`, `schedule_id` (FK to `workflow_schedules.id`), `fire_at`, `instance_id` null, `created_at`. Unique `(schedule_id, fire_at)`. This is a second guard beside the envelope dedupe key, so the table records each fire regardless of the outbox.

`downgrade()` drops the four tables in reverse order.

Test: `python/flowforge-sqlalchemy/tests/test_alembic_r3.py`:
- `upgrade_then_downgrade_clean` on a scratch database (name from `FLOWFORGE_TEST_PG_URL`, created and dropped by the test): after upgrade, the four tables exist; after downgrade to `r2`, none of them exist.
- `unique_schedule_key_rejects_duplicate`: insert the same `(tenant, def_key, trigger_id)` twice, expect `IntegrityError`.

Commit: `feat(sqlalchemy): scheduler, timer, and escalation-run tables`

### U1-6. Engine: emit timer envelopes

Edit `python/flowforge-core/src/flowforge/engine/fire.py`.

Add a helper in `fire.py` (next to `_enter_subworkflow`):

```python
def _timer_envelope(
    kind: Literal["wf.timer.armed", "wf.timer.cancelled", "wf.timer.paused", "wf.timer.resumed"],
    *,
    instance: Instance,
    tenant_id: str,
    state: str,
    timer_kind: Literal["timer", "sla_warn", "sla_breach", "hibernate_wake", "signal_timeout", "subworkflow_timeout"],
    event: str,
    due_at: datetime | None,
    now: datetime,
) -> OutboxEnvelope:
    """Body: {instance_id, tenant_id, state, seq, kind, event, due_at (ISO or null)}.
    dedupe_key: f"{kind}:{instance.id}:{state}:{timer_kind}:{instance.seq}"."""
```

Call sites (Phase 2, after the state change commits in memory, before returning from `fire()`):
- Entering a state with `timer_seconds`: `wf.timer.armed` with `timer_kind="timer"`, `event="timer_elapsed"`, `due_at = now + timer_seconds`.
- Entering a state with `sla` and `breach_seconds`: `wf.timer.armed` for `sla_breach`, and for `sla_warn` when `warn_pct` is set (S-16).
- Leaving any state that has pending timers: `wf.timer.cancelled` for each kind armed by that state (S-14).
- Entering `hibernate` or `signal_wait` while an SLA with `clock="calendar"` is armed: `wf.timer.paused` (S-15).
- Leaving one of those states: `wf.timer.resumed` (S-15).

Keep the in-memory `begin_timer` call as it is. It supports the host-driven path.

Tests (`python/flowforge-core/tests/unit/test_fire_timer_envelopes.py`), using the existing in-memory fire test fixtures (find them with `rg -n "def .*fixture|conftest" python/flowforge-core/tests`):
1. `timer_state_emits_armed`: a def with a `timer` state of 3600 seconds. Fire into it. The result's outbox list contains one `wf.timer.armed` with `due_at = now + 3600s` and `event == "timer_elapsed"`.
2. `leaving_timer_cancels`: fire the event that leaves the state. Outbox contains `wf.timer.cancelled` with the same `dedupe_key` pattern.
3. `failed_fire_emits_nothing`: a fire that raises in Phase 2 (use an effect that raises, the existing pattern in `tests/unit`) leaves the outbox empty. This proves G-03.
4. `sla_warn_and_breach_armed`: state with `warn_pct=80, breach_seconds=3600`: two `armed` envelopes, `sla_warn` at 2880 seconds and `sla_breach` at 3600.

Commit: `feat(core): timer and SLA envelopes from fire`

### U1-7. Scheduler package: sweeps and handlers

New package `python/flowforge-scheduler/` with `pyproject.toml`, `src/flowforge_scheduler/__init__.py`, `service.py` (main code, per the project rule), `views.py` (Pydantic models), `tests/`.

Dependencies: `flowforge-core`, `flowforge-sqlalchemy`, `flowforge-outbox-pg`, `sqlalchemy[asyncio]`, `asyncpg`, `croniter` (already in core per M0), `uuid6`.

Public API in `service.py`:

```python
class Scheduler:
    def __init__(self, *, session_factory: async_sessionmaker[AsyncSession], settings: SettingsPort,
                 metrics: MetricsPort, clock: Callable[[], datetime] = _utc_now) -> None: ...

    async def sweep_schedules_once(self, now: datetime | None = None, *, batch: int = 100) -> int:
        """Returns the number of schedule rows processed (S-06)."""

    async def sweep_timers_once(self, now: datetime | None = None, *, batch: int = 100) -> int:
        """Returns the number of timer rows fired (S-13)."""

    async def register_schedules(self, *, tenant_id: str, def_key: str, triggers: list[Trigger], now: datetime) -> None:
        """Upserts rows for each trigger; sets next_fire_at = first_fire_at. Idempotent (S-04 unique key)."""

    async def run_forever(self, stop: asyncio.Event) -> None:
        """Calls both sweeps every settings['scheduler.interval_seconds'] seconds (S-06). Returns when stop is set."""
```

Handlers (registered on `DrainWorker`, names from G-04):

```python
async def handle_schedule_fire(envelope: OutboxEnvelope, *, runtime: WorkflowRuntime) -> None: ...
    """Body: {schedule_id, tenant_id, def_key, trigger_id, fire_at, event, payload}.
    1. Insert into workflow_schedule_fires (ON CONFLICT DO NOTHING). If no row inserted, metric duplicate_suppressed, return.
    2. Load the latest published WorkflowDef for def_key (the host's definition store; core takes it as an argument).
    3. inst = new_instance(wd, instance_id=new_id(), initial_context={"schedule": {"trigger_id": ..., "fire_at": ..., "misfired": ...}}).
       Persist with InstanceStore.create_instance(inst, workflow_def=wd, tenant_id=tenant_id) before firing.
    4. result = await fire_request(wd, inst, FireRequest(event=<body.event>, tenant_id=<body.tenant_id>,
       idempotency_key=envelope.dedupe_key, payload=<body.payload>, principal=None)).
       fire_request signature: fire_request(wd: WorkflowDef, instance: Instance, request: FireRequest, **kwargs).
       A repeated key returns FireResult(duplicate=True) and leaves the instance untouched (engine/request.py).
    5. Persist the instance again with InstanceStore.put(inst, tenant_id=tenant_id). Record metric lag = now - fire_at.
    """

async def handle_timer_fire(envelope: OutboxEnvelope, *, runtime: WorkflowRuntime) -> None: ...
    """Body: {timer_id, instance_id, state, seq, event}.
    Reload the instance. If instance.state != state or instance.seq != seq, mark the timer row cancelled with audit `timer.stale` and return.
    Otherwise: wd = latest WorkflowDef for the instance's def_key and def_version (instance.def_version, pinned).
    result = await fire_request(wd, inst, FireRequest(event=<body.event>, tenant_id=<body.tenant_id>,
    idempotency_key=f"timer:{timer_id}")). Then InstanceStore.put(inst, tenant_id=tenant_id).
    """
```

Read `python/flowforge-core/src/flowforge/engine/request.py` before writing these. The `FireRequest` fields are `event`, `tenant_id`, `idempotency_key`, `payload`, `principal`, `jtbd_id`, `jtbd_version`, `trace_id` (`engine/request.py`). There is no `def_key` or `instance_id` field on it.

Sweep SQL: follow S-06 exactly. Use `select(...).where(...).order_by(...).limit(batch).with_for_update(skip_locked=True)` in one transaction that also inserts the outbox row and updates `next_fire_at`. The outbox insert uses the same session, so the envelope and the state change commit together (G-03).

Tests (`python/flowforge-scheduler/tests/`, real Postgres via `FLOWFORGE_TEST_PG_URL`, scratch database per G-11):
1. `sweep_fires_due_row_once`: one cron schedule due now. Run `sweep_schedules_once` twice at the same `now`. The outbox has exactly one `wf.schedule.fire` row, and `next_fire_at` advanced once.
2. `concurrent_sweepers_no_double_fire`: 20 schedules due, 4 concurrent `sweep_schedules_once` calls with `asyncio.gather` on separate sessions. Total outbox rows for `wf.schedule.fire` equals 20. Canary: run the same test with the `FOR UPDATE SKIP LOCKED` clause removed in a scratch copy and assert it fails with a duplicate or a lock wait. Record the result. A test never seen to fail proves nothing.
3. `misfire_skip_advances_without_fire`: schedule with `misfire="skip"`, now 1 hour after due. No outbox row. `next_fire_at` moves past now. Audit `schedule.misfire_skipped` written.
4. `dst_gap_fires_once`: cron across the spring gap (see M1 U1-2). One outbox row at the shifted instant.
5. `handle_schedule_fire_duplicate_suppressed`: run the handler twice with the same envelope. One instance exists. Metric `flowforge_schedule_duplicate_suppressed_total` increments by 1.
6. `timer_stale_cancelled`: timer row for state `a`, instance moved to `b`. `handle_timer_fire` marks the row `cancelled` and writes no fire.

Commit per sub-step: `feat(scheduler): schedule sweep with skip-locked claims`, then `feat(scheduler): timer sweep and stale-timer handling`.

### U1-8. SLA and escalation execution

Edit `python/flowforge-scheduler/src/flowforge_scheduler/service.py`.

```python
async def run_escalations(self, *, instance_id: str, state: str, seq: int, trigger_kind: str, now: datetime) -> int:
    """Loads Escalation rows for the state from the definition, calls plan_escalations (U1-4) with prior runs
    from workflow_escalation_runs, inserts one row per planned run BEFORE emitting actions (S-20), and
    emits one wf.escalation.action envelope per action with dedupe_key
    f"esc:{instance_id}:{seq}:{escalation_id}:{run_no}:{action_index}" (S-21). Returns count of runs."""
```

Action handling (S-23), in an `EscalationActionHandler` registered with `DrainWorker`:
- `notify`: `NotificationPort.send(template=action.template, recipients=...)`. Recipients: `RbacResolver.list_principals_with(permission="workflow.task.claim", scope=...)` capped at 200. If the role is set, use `role` as the scope. Read the port first; the existing signature is in `python/flowforge-core/src/flowforge/ports/rbac.py`.
- `reassign`: calls the M2 reassign path. Until M2 lands, the handler raises `NotImplementedError("reassign needs M2")` and the envelope is marked `failed` by the drain worker. This is a visible, deliberate gap, not a silent no-op.
- `fire_event`: `fire_request` on the instance with `event=action.template` (the event name is stored in `template` for this kind; document it in the DSL docs).
- `create_ops_task`: `TaskTrackerPort.create_task(kind="escalation", ref=instance_id, note=action.template or "")`.

Tests (`python/flowforge-scheduler/tests/test_escalation_exec.py`):
1. `level_one_runs_then_level_two_at_its_time`: virtual clock. Run at due+0: one run. Run at due+3600: second run for level 2. Run at due+3600 again: no new run.
2. `run_row_written_before_action`: canary. Patch `NotificationPort.send` to raise. The `workflow_escalation_runs` row still exists after the failure (because it committed first). Assert the envelope is `failed`, not lost.
3. `manual_endpoint_continues_run_no`: after two automatic runs, `POST /instances/{id}/escalations/{escalation_id}` produces run_no 3.

Commit: `feat(scheduler): escalation execution with run ledger`

### U1-9. Sweep wiring and business SLA

Engine side: when entering a state with `sla.clock == "business"`, the `due_at` in the `wf.timer.armed` envelope comes from `business_deadline(now, breach_seconds, calendar)`. The calendar is loaded from `business_calendars` by `calendar_key` and built into a `BusinessCalendarView`.

The engine cannot read the database (G-02). So the host resolves the calendar and passes it in. Add to the `fire()` call path an optional argument `calendars: Mapping[str, BusinessCalendarView] | None = None`. When an SLA uses `business` and the key is missing from the mapping, the fire fails before Phase 2 with `ValueError("calendar not provided: <key>")`. This is a deliberate fail-closed rule.

Test: `business_sla_uses_calendar_due`: state with a business SLA of 3600s, start Friday 16:00 UTC, calendar Mon to Fri 09:00 to 17:00 UK. `wf.timer.armed` `due_at` is Monday 09:00 UK plus the remaining time. Compute it from U1-3's test values; do not guess.

Test: `missing_calendar_fails_closed`: no mapping passed, expect `ValueError` and an empty outbox.

Commit: `feat(core): business SLA deadlines from host-supplied calendars`

### U1-10. Pause and resume for hibernate and signal_wait

Engine: pause only SLA rows with `pause_aware` true (S-15). Remaining seconds use the clock of the row: calendar seconds for calendar, business seconds for business (the business case calls `business_deadline` on resume with the elapsed pause time). Implement remaining-business-seconds as "working seconds between now and due_at under the calendar" (a helper `business_seconds_between(start, end, calendar)` in `business_time.py`, with its own tests).

Test: `pause_resume_preserves_remaining_calendar`: SLA of 3600s, enter `signal_wait` after 1200s, wait 10000s, leave. The resumed `due_at` is `now + 2400s`.

Commit: `feat(core): pause-aware SLA across hibernate and signal_wait`

### U1-11. Deprecate the old SLA scan

Edit `check_sla_breaches` in `sla_scheduler.py`: keep the signature. Add to its docstring "Deprecated: the scheduler sweeps timers (M1 S-13). Kept for hosts that pass candidates." Add a `DeprecationWarning` only when called from the scheduler package. Do not warn for existing hosts.

Test: `legacy_scan_still_works`: existing tests of `check_sla_breaches` pass unchanged (run the current test file).

Commit: `refactor(core): mark candidate-list SLA scan as legacy`

## Flag

`scheduler.enabled` (S-26) defaults false. Arming and cancelling still happen.

## Acceptance criteria

- All named tests above pass. Each canary (`concurrent_sweepers_no_double_fire` without SKIP LOCKED, `run_row_written_before_action`) is shown to fail once and its failure output is recorded in the PR description.
- `uv run pytest python/flowforge-core/tests -q` and `uv run pytest python/flowforge-scheduler/tests -q` pass.
- `bash scripts/ci/ratchets/check.sh` passes. Check: no f-string SQL in the sweep. Use bound parameters only.
- `make audit-2026-conformance-p0` passes. The new package does not add I/O to core (check with the existing conformance test).
- Virtual clock is used for every time-dependent test. No test sleeps.
- docs-qa clean on `docs/plans/sota-parity/`.
- Docs: `docs/scheduler.md` page written with the trigger table, misfire table, and DST note. Example in `examples/scheduled-report/` with one cron trigger.

## Commit order

1. `feat(core): trigger, SLA clock, and escalation ladder fields` (U1-1)
2. `feat(core): pure schedule evaluation with DST rules` (U1-2)
3. `feat(core): business-time deadline over a working calendar` (U1-3)
4. `feat(core): escalation ladder planning` (U1-4)
5. `feat(sqlalchemy): scheduler, timer, and escalation-run tables` (U1-5)
6. `feat(core): timer and SLA envelopes from fire` (U1-6)
7. `feat(scheduler): schedule sweep with skip-locked claims` (U1-7a)
8. `feat(scheduler): timer sweep and stale-timer handling` (U1-7b)
9. `feat(scheduler): escalation execution with run ledger` (U1-8)
10. `feat(core): business SLA deadlines from host-supplied calendars` (U1-9)
11. `feat(core): pause-aware SLA across hibernate and signal_wait` (U1-10)
12. `refactor(core): mark candidate-list SLA scan as legacy` (U1-11)
13. `docs(scheduler): trigger, misfire, and DST reference` (docs and example)

Push after each commit (CLAUDE.md standing rule). No AI attribution lines.

## Not in scope

- Multi-region scheduling.
- Cron expressions with seconds field (five fields only, S-01).
- A UI for schedules (designer trigger editor is M4).
