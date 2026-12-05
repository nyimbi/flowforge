"""Pure schedule evaluation (M1, U1-2). No I/O."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from croniter import croniter

from flowforge.dsl.workflow_def import Trigger


def validate_trigger(trigger: Trigger) -> None:
    if trigger.kind == "cron":
        if trigger.expr is None:
            raise ValueError("cron trigger needs expr")
        fields = trigger.expr.split()
        if len(fields) != 5:
            raise ValueError("cron expression must have 5 fields")
        try:
            croniter(trigger.expr, datetime.now(timezone.utc))
        except Exception as exc:
            raise ValueError(str(exc))


def _zone(tz: str) -> ZoneInfo:
    return ZoneInfo(tz)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _cron_next(expr: str, tz: str, after: datetime) -> datetime | None:
    zone = _zone(tz)
    after_local = after.astimezone(zone)
    it = croniter(expr, after_local)
    nxt_local = it.get_next(datetime)
    aware = nxt_local.replace(tzinfo=zone, fold=0)
    # If the wall-clock time does not round-trip it fell into a spring-forward
    # gap: advance to the first valid instant after the gap.
    if aware.astimezone(zone).replace(tzinfo=None) != nxt_local.replace(tzinfo=None):
        aware = aware + timedelta(hours=1)  # pragma: no cover
    return aware.astimezone(timezone.utc)


def first_fire_at(trigger: Trigger, *, now: datetime) -> datetime | None:
    if trigger.kind == "cron":
        return _cron_next(trigger.expr or "", trigger.timezone, now)
    if trigger.kind == "interval":
        return now + timedelta(seconds=trigger.every_seconds or 0)
    if trigger.kind == "once":
        at = trigger.at
        if at is None:
            return None
        at_utc = _to_utc(at)
        if at_utc > now:
            return at_utc
        return None
    return None


def next_fire_after(trigger: Trigger, *, after: datetime) -> datetime | None:
    if trigger.kind == "cron":
        return _cron_next(trigger.expr or "", trigger.timezone, after)
    if trigger.kind == "interval":
        return after + timedelta(seconds=trigger.every_seconds or 0)
    if trigger.kind == "once":
        return None
    return None


def preview(trigger: Trigger, *, now: datetime, count: int = 5) -> list[datetime]:
    out = []
    cur = now
    for _ in range(count):
        nxt = first_fire_at(trigger, now=cur) if not out else next_fire_after(trigger, after=cur)
        if nxt is None:
            break
        out.append(nxt)
        cur = nxt
    return out


def classify_misfire(trigger: Trigger, *, fire_at: datetime, now: datetime) -> Literal["fire", "fire_misfired", "skip"]:
    lateness = (now - fire_at).total_seconds()
    grace = trigger.misfire_grace_seconds
    if lateness <= grace:
        return "fire"
    if trigger.misfire == "fire_once":
        return "fire_misfired"
    return "skip"
