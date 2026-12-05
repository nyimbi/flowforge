# Scheduler

FlowForge schedules and timers are durable: a schedule or timer survives a
restart because it lives in the database, not in a process-local list.

## Trigger kinds

| Kind | Fields | Behaviour |
|---|---|---|
| `cron` | `expr` (five fields), `timezone` (IANA) | Fires at each matching local wall-clock time in the given zone. |
| `interval` | `every_seconds` (>= 60) | Fires every N seconds of UTC real time. DST is ignored. |
| `once` | `at` (tz-aware instant) | Fires once at the stated instant; uses its stated offset and ignores the zone. |

## Misfire policy

| Policy | Behaviour when a fire is late beyond `misfire_grace_seconds` |
|---|---|
| `fire_once` | Fires with payload fields `misfired: true` and `lateness_seconds`. |
| `skip` | Does not fire; writes audit kind `schedule.misfire_skipped`. |

In both cases `next_fire_at` advances to the next occurrence after now.

## DST note

Occurrences are computed in the trigger's IANA zone. A local wall-clock time
that does not exist (spring-forward gap) fires at the first valid instant
after the gap. A local time that occurs twice (fall-back overlap) fires once,
at the first occurrence (`fold=0`). Interval triggers add seconds to UTC and
ignore DST.

## Flags

`scheduler.enabled` (default false) controls schedule and timer sweeps.
Arming and cancelling of `wf.timer.armed` / `wf.timer.cancelled` envelopes
still happen regardless of the flag.

## Persistence

Schedules, timers, escalation runs, and schedule fires are stored in
`workflow_schedules`, `workflow_timers`, `workflow_escalation_runs`, and
`workflow_schedule_fires` (Alembic revision `r3_scheduler_timers`). Sweeps
claim due rows with `FOR UPDATE SKIP LOCKED`, so any number of workers may
run without a leader lock.
