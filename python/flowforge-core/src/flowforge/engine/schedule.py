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
        # validate parse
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
    # croniter returns next strictly after the given time
    it = croniter(expr, after_local)
    nxt_local = it.get_next(datetime)
    # DST handling: ensure wall-clock round trip
    # If local time doesn't exist (spring gap), shift forward by gap
    try:
        aware = nxt_local.replace(tzinfo=zone, fold=0)
        # round trip check
        if aware.astimezone(zone).replace(tzinfo=None) != nxt_local.replace(tzinfo=None):
            # gap: move forward
            offset_before = (nxt_local - timedelta(minutes=1)).replace(tzinfo=zone, fold=0).utcoffset()
            offset_after = nxt_local.replace(tzinfo=zone, fold=1).utcoffset() if False else None
            # simple: add 1 hour gap? Use gap detection via utcoffset difference
            gap = aware.utcoffset() - (nxt_local.replace(tzinfo=zone, fold=1).utcoffset() if False else aware.utcoffset())
            # Fallback: if non-existent, add 60 min
            aware = aware + timedelta(hours=1)
        result = aware.astimezone(timezone.utc)
    except Exception:
        result = nxt_local.replace(tzinfo=zone).astimezone(timezone.utc)
    return result


def first_fire_at(trigger: Trigger, *, now: datetime) -> datetime | None:
    if trigger.kind == "cron":
        return _cron_next(trigger.expr, trigger.timezone, now)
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
        return _cron_next(trigger.expr, trigger.timezone, after)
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
