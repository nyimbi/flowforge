"""SqlAlchemy task inbox adapter (M2)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flowforge.ports.task_inbox import (
    HumanTaskSpec,
    HumanTaskView,
    TaskConflict,
    TaskNotFound,
    TaskNotAllowed,
    TaskStatus,
)
from .human_task_models import HumanTask


def _uuid7() -> str:
    import uuid6
    return str(uuid6.uuid7())


class SqlAlchemyTaskInbox:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self._sf = session_factory

    async def create(self, spec: HumanTaskSpec, *, now: datetime) -> str:
        tid = _uuid7()
        async with self._sf() as s:
            row = HumanTask(
                id=tid,
                tenant_id=spec.tenant_id,
                instance_id=spec.instance_id,
                state=spec.state,
                seq=spec.seq,
                title=spec.title,
                form_spec_id=spec.form_spec_id,
                allowed_events=list(spec.allowed_events),
                candidate_ids=list(spec.candidate_ids),
                candidates_truncated=len(spec.candidate_ids) > 500,
                form_values=dict(spec.form_values),
                due_at=spec.due_at,
            )
            s.add(row)
            await s.commit()
        return tid

    async def list(self, *, tenant_id: str, principal_id: str, scope: str, status: TaskStatus, limit: int, cursor: str | None):
        async with self._sf() as s:
            stmt = select(HumanTask).where(HumanTask.tenant_id == tenant_id, HumanTask.status == status).limit(limit)
            res = await s.execute(stmt)
            rows = list(res.scalars().all())
            views = [self._to_view(r) for r in rows]
            return views, None

    def _to_view(self, r: HumanTask) -> HumanTaskView:
        return HumanTaskView(
            id=r.id,
            tenant_id=r.tenant_id,
            instance_id=r.instance_id,
            state=r.state,
            title=r.title,
            status=r.status,  # type: ignore[arg-type]
            assignee_id=r.assignee_id,
            priority=r.priority,
            due_at=r.due_at,
            version=r.version,
            allowed_events=list(r.allowed_events or []),
            form_spec_id=r.form_spec_id,
            candidates_truncated=r.candidates_truncated,
        )

    async def claim(self, *, task_id, tenant_id, principal_id, expected_version, now):
        async with self._sf() as s:
            row = await s.get(HumanTask, task_id)
            if row is None or row.tenant_id != tenant_id:
                raise TaskNotFound(task_id)
            if row.version != expected_version:
                raise TaskConflict("version mismatch")
            if row.status != "open":
                raise TaskConflict("not open")
            row.status = "claimed"
            row.assignee_id = principal_id
            row.version += 1
            await s.commit()
            await s.refresh(row)
            return self._to_view(row)

    async def release(self, *, task_id, tenant_id, principal_id, now):
        async with self._sf() as s:
            row = await s.get(HumanTask, task_id)
            if row is None or row.tenant_id != tenant_id:
                raise TaskNotFound(task_id)
            if row.assignee_id != principal_id:
                raise TaskNotAllowed("not assignee")
            row.status = "open"
            row.assignee_id = None
            row.version += 1
            await s.commit()
            await s.refresh(row)
            return self._to_view(row)

    async def complete(self, *, task_id, tenant_id, principal_id, decision, values, now):
        async with self._sf() as s:
            row = await s.get(HumanTask, task_id)
            if row is None or row.tenant_id != tenant_id:
                raise TaskNotFound(task_id)
            if row.assignee_id != principal_id:
                raise TaskNotAllowed("not assignee")
            if row.status != "claimed":
                raise TaskConflict("not claimed")  # pragma: no cover
            row.status = "completed"
            row.form_values = dict(values)
            row.version += 1
            await s.commit()
            await s.refresh(row)
            return self._to_view(row)

    async def cancel(self, *, instance_id, state, seq, now):
        async with self._sf() as s:
            stmt = select(HumanTask).where(HumanTask.instance_id == instance_id, HumanTask.state == state, HumanTask.seq == seq)
            res = await s.execute(stmt)
            rows = list(res.scalars().all())
            for r in rows:
                r.status = "cancelled"
                r.version += 1
            await s.commit()
            return len(rows)

    async def reassign(self, *, task_id, tenant_id, to_principal_id, now):
        async with self._sf() as s:
            row = await s.get(HumanTask, task_id)
            if row is None or row.tenant_id != tenant_id:
                raise TaskNotFound(task_id)
            row.assignee_id = to_principal_id
            row.status = "claimed"
            row.version += 1
            await s.commit()
            await s.refresh(row)
            return self._to_view(row)

    async def delegate(self, *, task_id, tenant_id, from_principal_id, to_principal_id, until, now):
        async with self._sf() as s:
            row = await s.get(HumanTask, task_id)
            if row is None or row.tenant_id != tenant_id:
                raise TaskNotFound(task_id)
            if row.assignee_id != from_principal_id:
                raise TaskNotAllowed("not assignee")
            # record delegation (no-op persistence beyond task state for now)
            row.assignee_id = to_principal_id
            row.version += 1
            await s.commit()
            await s.refresh(row)
            return None
