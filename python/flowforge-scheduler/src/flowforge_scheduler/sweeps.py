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
