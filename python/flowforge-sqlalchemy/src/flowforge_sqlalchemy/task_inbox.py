"""SqlAlchemy task inbox adapter (M2)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flowforge.ports.types import Principal
from flowforge.ports.task_inbox import (
    HumanTaskSpec,
    HumanTaskView,
    TaskConflict,
    TaskNotFound,
    TaskNotAllowed,
    TaskInvalid,
    FieldError,
    TaskStatus,
)
from .human_task_models import HumanTask, HumanTaskCandidate, HumanTaskDelegation


def _uuid7() -> str:
    import uuid6
    return str(uuid6.uuid7())


class SqlAlchemyTaskInbox:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], rbac=None, audit=None, hub=None):
        self._sf = session_factory
        self._rbac = rbac
        self._audit = audit
        self._hub = hub

    async def _publish(self, kind: str, view) -> None:
        if self._hub is None:
            return
        try:
            await self._hub.publish({
                "kind": kind,
                "topic": f"tasks:{view.tenant_id}",
                "payload": {
                    "id": view.id,
                    "status": view.status,
                    "version": view.version,
                    "instance_id": view.instance_id,
                    "state": view.state,
                },
            })
        except Exception as exc:  # pragma: no cover
            import logging
            logging.getLogger(__name__).debug("task event publish failed: %s", exc)

    async def create(self, spec: HumanTaskSpec, *, now: datetime) -> str:
        async with self._sf() as s:
            existing = await s.execute(
                select(HumanTask).where(
                    HumanTask.instance_id == spec.instance_id,
                    HumanTask.state == spec.state,
                    HumanTask.seq == spec.seq,
                )
            )
            found = existing.scalars().first()
            if found is not None:
                return found.id
            tid = _uuid7()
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
            for pid in spec.candidate_ids[:500]:
                s.add(HumanTaskCandidate(
                    id=_uuid7(), task_id=tid, principal_id=pid,
                    tenant_id=spec.tenant_id,
                ))
            await s.commit()
        if self._audit is not None:
            try:
                from flowforge.ports.types import AuditEvent
                await self._audit.record(AuditEvent(
                    kind="task.created",
                    subject_kind="human_task",
                    subject_id=tid,
                    tenant_id=spec.tenant_id,
                    actor_user_id=None,
                    payload={"instance_id": spec.instance_id, "state": spec.state},
                ))
            except Exception as exc:  # pragma: no cover
                import logging
                logging.getLogger(__name__).debug("task.created audit failed: %s", exc)
            if self._audit is not None and len(spec.candidate_ids) > 500:
                try:
                    from flowforge.ports.types import AuditEvent
                    await self._audit.record(AuditEvent(
                        kind="task.candidates_truncated", subject_kind="human_task",
                        subject_id=tid, tenant_id=spec.tenant_id,
                        actor_user_id=None,
                        payload={"candidates": len(spec.candidate_ids), "stored": 500},
                    ))
                except Exception as exc:  # pragma: no cover
                    import logging
                    logging.getLogger(__name__).debug("truncation audit failed: %s", exc)
        return tid

    async def list(self, *, tenant_id: str, principal_id: str, scope: str = "group", status: TaskStatus = "open", limit: int = 50, cursor: str | None = None):
        import base64
        import json
        if not (1 <= limit <= 100):
            raise TaskInvalid(errors=[FieldError("limit", "max", "limit must be between 1 and 100")])
        key = None
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode() + b"=" * (-len(cursor) % 4))
                key = json.loads(raw)
            except Exception as exc:
                raise TaskInvalid(errors=[FieldError("cursor", "format", str(exc))])
        async with self._sf() as s:
            stmt = select(HumanTask).where(HumanTask.tenant_id == tenant_id, HumanTask.status == status)
            if scope == "group":
                stmt = stmt.where(HumanTask.id.in_(
                    select(HumanTaskCandidate.task_id).where(HumanTaskCandidate.principal_id == principal_id)
                ))
            elif scope == "mine":
                stmt = stmt.where(
                    (HumanTask.assignee_id == principal_id)
                    | HumanTask.id.in_(
                        select(HumanTaskDelegation.task_id).where(
                            HumanTaskDelegation.to_principal_id == principal_id
                        )
                    )
                )
            elif scope == "all":
                if self._rbac is not None:
                    from flowforge.ports.types import Scope, Principal
                    allowed = await self._rbac.has_permission(
                        Principal(user_id=principal_id), "workflow.task.reassign",
                        Scope(tenant_id=tenant_id, resource_kind="task"),
                    )
                    if not allowed:
                        raise TaskNotAllowed("no reassign permission")
            if key is not None:
                due_at_iso, priority, tid = key
                # Keyset: NULLS LAST ordering. Rows after cursor are those with
                # a due_at strictly greater, or same due_at with lower priority,
                # or same both with greater id. NULL due_at sorts last.
                from sqlalchemy import or_, cast, String
                if due_at_iso is None:
                    stmt = stmt.where(HumanTask.due_at.is_(None), HumanTask.priority <= priority, HumanTask.id > tid)
                else:
                    from datetime import datetime
                    d = datetime.fromisoformat(due_at_iso)
                    stmt = stmt.where(
                        or_(
                            HumanTask.due_at > d,
                            (HumanTask.due_at == d) & (HumanTask.priority < priority),
                            (HumanTask.due_at == d) & (HumanTask.priority == priority) & (HumanTask.id > tid),
                            HumanTask.due_at.is_(None),
                        )
                    )
            stmt = stmt.order_by(HumanTask.due_at.asc().nullslast(), HumanTask.priority.desc(), HumanTask.id).limit(limit + 1)
            res = await s.execute(stmt)
            rows = list(res.scalars().all())
        has_more = len(rows) > limit
        rows = rows[:limit]
        views = [self._to_view(r) for r in rows]
        next_cursor = None
        if has_more and rows:
            last = rows[-1]
            next_cursor = base64.urlsafe_b64encode(json.dumps([
                last.due_at.isoformat() if last.due_at else None, last.priority, last.id,
            ]).encode()).decode().rstrip("=")
        return views, next_cursor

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
            if self._rbac is not None:
                from flowforge.ports.types import Scope
                scope = Scope(tenant_id=tenant_id, resource_id=row.instance_id, resource_kind="instance")
                allowed = await self._rbac.has_permission(
                    Principal(user_id=principal_id), "workflow.task.claim", scope
                )
                if not allowed:
                    raise TaskNotAllowed("no claim permission")
            cand = await s.execute(
                select(HumanTaskCandidate).where(
                    HumanTaskCandidate.task_id == task_id,
                    HumanTaskCandidate.principal_id == principal_id,
                )
            )
            if cand.scalars().first() is None:
                raise TaskNotAllowed("not a candidate")
            # Atomic version check (T-05): the WHERE clause is what makes
            # concurrent claims single-winner.
            from sqlalchemy import CursorResult, update
            from typing import cast
            result = cast(CursorResult, await s.execute(
                update(HumanTask).where(
                    HumanTask.id == task_id,
                    HumanTask.tenant_id == tenant_id,
                    HumanTask.status == "open",
                    HumanTask.version == expected_version,
                ).values(
                    status="claimed", assignee_id=principal_id,
                    version=HumanTask.version + 1, claimed_at=now,
                    updated_at=now,
                )))
            if result.rowcount != 1:  # pragma: no cover - lost race after pre-check
                raise TaskConflict("task is no longer open")
            await s.commit()
            await s.refresh(row)
            view = self._to_view(row)
        await self._publish("task.claimed", view)
        return view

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
            if row.status == "completed":
                # Completion is idempotent: replaying it changes nothing.
                return self._to_view(row)
            caller_ok = row.assignee_id == principal_id
            if not caller_ok:
                delegate = await s.execute(
                    select(HumanTaskDelegation).where(
                        HumanTaskDelegation.task_id == task_id,
                        HumanTaskDelegation.to_principal_id == principal_id,
                        HumanTaskDelegation.until > now,
                    )
                )
                caller_ok = delegate.scalars().first() is not None
            if not caller_ok:
                raise TaskNotAllowed("not assignee or delegate")
            if row.status != "claimed":
                raise TaskConflict("not claimed")  # pragma: no cover
            if decision not in (row.allowed_events or []):
                raise TaskInvalid(errors=[FieldError("decision", "enum", "decision not allowed")])
            row.status = "completed"
            row.form_values = dict(values)
            row.version += 1
            await s.commit()
            await s.refresh(row)
            view = self._to_view(row)
        await self._publish("task.completed", view)
        return view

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
        from datetime import timedelta
        if until is None or until <= now:
            raise TaskInvalid(errors=[FieldError("until", "format", "until must be in the future")])
        if until - now > timedelta(days=14):
            raise TaskInvalid(errors=[FieldError("until", "max", "delegation exceeds 14 days")])
        async with self._sf() as s:
            row = await s.get(HumanTask, task_id)
            if row is None or row.tenant_id != tenant_id:
                raise TaskNotFound(task_id)
            if row.assignee_id != from_principal_id:
                raise TaskNotAllowed("not assignee")
            s.add(HumanTaskDelegation(
                id=_uuid7(), task_id=task_id, from_principal_id=from_principal_id,
                to_principal_id=to_principal_id, until=until,
            ))
            await s.commit()
        if self._audit is not None:
            try:
                from flowforge.ports.types import AuditEvent
                await self._audit.record(AuditEvent(kind="task.delegated", subject_kind="human_task", subject_id=task_id, tenant_id=tenant_id, actor_user_id=from_principal_id, payload={"to": to_principal_id}))
            except Exception as exc:  # pragma: no cover
                import logging
                logging.getLogger(__name__).debug("task.delegated audit failed: %s", exc)
        return None


async def handle_human_task_create(env, *, inbox: SqlAlchemyTaskInbox, rbac, now):
    """Resolve candidates via RBAC and create the human task (U2-5)."""
    body = getattr(env, "body", {}) or {}
    from flowforge.ports.task_inbox import HumanTaskSpec
    from flowforge.ports.types import Scope

    tenant_id = body.get("tenant_id", "default")
    def_key = body.get("def_key", "")
    scope = Scope(tenant_id=tenant_id, resource_id=def_key, resource_kind="def")
    principals = await rbac.list_principals_with(permission="workflow.task.claim", scope=scope)
    candidate_ids = sorted({p.user_id for p in principals})[:500]
    due_at = body.get("due_at")
    if due_at:
        from datetime import datetime
        due_at = datetime.fromisoformat(due_at)
    spec = HumanTaskSpec(
        instance_id=body.get("instance_id", ""),
        tenant_id=tenant_id,
        def_key=def_key,
        state=body.get("state", ""),
        seq=body.get("seq", 0),
        title=body.get("title") or body.get("state", ""),
        form_spec_id=body.get("form_spec_id"),
        allowed_events=list(body.get("allowed_events") or []),
        form_values={},
        due_at=due_at,
        candidate_ids=candidate_ids,
    )
    return await inbox.create(spec, now=now)
