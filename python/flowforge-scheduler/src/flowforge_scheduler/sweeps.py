"""Scheduler sweeps (M1 U1-7)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge_sqlalchemy.schedule_models import WorkflowSchedule, WorkflowTimer


async def sweep_schedules(session: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    """Select due schedules (FOR UPDATE SKIP LOCKED) and return their rows."""
    stmt = (
        select(WorkflowSchedule)
        .where(WorkflowSchedule.enabled.is_(True))
        .where(WorkflowSchedule.next_fire_at <= now)
        .order_by(WorkflowSchedule.next_fire_at)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    res = await session.execute(stmt)
    rows = list(res.scalars().all())
    return [{"id": r.id, "tenant_id": r.tenant_id, "def_key": r.def_key, "trigger_id": r.trigger_id, "next_fire_at": r.next_fire_at} for r in rows]


async def sweep_timers(session: AsyncSession, now: datetime) -> list[dict[str, Any]]:
    stmt = (
        select(WorkflowTimer)
        .where(WorkflowTimer.status == "pending")
        .where(WorkflowTimer.due_at.isnot(None))
        .where(WorkflowTimer.due_at <= now)
        .order_by(WorkflowTimer.due_at)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    res = await session.execute(stmt)
    rows = list(res.scalars().all())
    return [{"id": r.id, "instance_id": r.instance_id, "state": r.state, "kind": r.kind, "event": r.event, "due_at": r.due_at} for r in rows]


async def _flag_enabled(settings, key: str, default: bool = True) -> bool:
    """Read a host setting at call time; absent means the documented default."""
    if settings is None:
        return default
    value = await settings.get(key)
    return default if value is None else bool(value)


async def sweep_schedules_once(session, *, now, batch=100, settings=None):
    """Claim due schedules, emit outbox envelopes, advance next_fire_at in one transaction."""
    if not await _flag_enabled(settings, "scheduler.enabled", True):
        return 0
    from datetime import timezone
    from flowforge.dsl.workflow_def import Trigger
    from flowforge.engine.schedule import classify_misfire, next_fire_after
    from flowforge.ids import new_id
    from flowforge_sqlalchemy.models import OutboxMessage

    stmt = (
        select(WorkflowSchedule)
        .where(WorkflowSchedule.enabled.is_(True))
        .where(WorkflowSchedule.next_fire_at <= now)
        .order_by(WorkflowSchedule.next_fire_at)
        .limit(batch)
        .with_for_update(skip_locked=True)
    )
    res = await session.execute(stmt)
    rows = list(res.scalars().all())
    emitted = 0
    for r in rows:
        fire_at = r.next_fire_at
        trigger = None
        try:
            trigger = Trigger.model_validate(r.spec or {})
            nxt = next_fire_after(trigger, after=now)
        except Exception:
            nxt = None
        compare_now = (
            now.replace(tzinfo=None) if fire_at.tzinfo is None and now.tzinfo else now
        )
        if trigger is not None and classify_misfire(
            trigger, fire_at=fire_at, now=compare_now,
        ) == "skip":
            # A missed window with misfire=skip advances without emitting.
            r.next_fire_at = nxt or fire_at
            r.last_fired_at = now
            await session.commit()
            continue
        # dedupe key
        dedupe = f"sched:{r.id}:{fire_at.isoformat()}"
        from sqlalchemy import text as _text
        dialect = session.get_bind().dialect.name
        body = __import__("json").dumps({
            "schedule_id": r.id, "tenant_id": r.tenant_id, "def_key": r.def_key,
            "trigger_id": r.trigger_id, "fire_at": fire_at.isoformat(),
            "event": getattr(trigger, "event", "scheduled"),
            "payload": getattr(trigger, "payload", {}),
        })
        oid = new_id()
        if dialect == "sqlite":
            await session.execute(
                _text("""INSERT OR IGNORE INTO outbox
                    (id, kind, tenant_id, body, status, retries, created_at, dedupe_key)
                    VALUES (:id, 'wf.schedule.fire', :tenant, :body, 'pending', 0, CURRENT_TIMESTAMP, :dedupe)"""),
                {"id": oid, "tenant": r.tenant_id, "body": body, "dedupe": dedupe},
            )
        else:
            await session.execute(
                _text("""
                INSERT INTO outbox (id, kind, tenant_id, body, status, retries, created_at, dedupe_key)
                VALUES (:id, 'wf.schedule.fire', :tenant, CAST(:body AS JSONB), 'pending', 0, now(), :dedupe)
                ON CONFLICT (dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
                """),
                {"id": oid, "tenant": r.tenant_id, "body": body, "dedupe": dedupe},
            )
        r.next_fire_at = nxt or fire_at
        r.last_fired_at = now
        emitted += 1
    await session.commit()
    return emitted
