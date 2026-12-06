"""Sub-workflow links (M3)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UuidStr


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowInstanceLink(Base):
    __tablename__ = "workflow_instance_links"

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    parent_instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    child_instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    parent_def_key: Mapped[str] = mapped_column(String(255), nullable=False)
    child_def_key: Mapped[str] = mapped_column(String(255), nullable=False)
    child_def_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), nullable=False, default=_utcnow)


class SqlAlchemySubworkflowLinks:
    """Persistence for sub-workflow links (U3-5)."""

    def __init__(self, session_factory):
        self._sf = session_factory

    async def running_for(self, parent_instance_id, parent_state):
        from sqlalchemy import select
        async with self._sf() as s:
            res = await s.execute(
                select(WorkflowInstanceLink).where(
                    WorkflowInstanceLink.parent_instance_id == parent_instance_id,
                    WorkflowInstanceLink.state == parent_state,
                    WorkflowInstanceLink.status == "running",
                )
            )
            return res.scalars().first()

    async def for_child(self, child_instance_id):
        from sqlalchemy import select
        async with self._sf() as s:
            res = await s.execute(
                select(WorkflowInstanceLink).where(
                    WorkflowInstanceLink.child_instance_id == child_instance_id
                )
            )
            return res.scalars().first()

    async def insert(self, *, parent_instance_id, parent_def_key, child_instance_id, child_def_key, child_def_version, tenant_id, state="", status="running"):
        from flowforge.ids import new_id
        async with self._sf() as s:
            link = WorkflowInstanceLink(
                id=new_id(), parent_instance_id=parent_instance_id,
                child_instance_id=child_instance_id, state=state, parent_def_key=parent_def_key,
                child_def_key=child_def_key, child_def_version=child_def_version,
                status=status,
            )
            s.add(link)
            await s.commit()
            await s.refresh(link)
            return link

    async def set_status(self, link_id, status, result=None):
        async with self._sf() as s:
            link = await s.get(WorkflowInstanceLink, link_id)
            if link is not None:
                link.status = status
                await s.commit()


async def handle_subworkflow_start(envelope, *, instances, definitions, links, now, audit=None):
    """Spawn a child and record the link (U3-5)."""
    body = getattr(envelope, "body", {}) or {}
    # The engine carries tenancy on the envelope; older hosts put it in the
    # body. Prefer the envelope so children never land in the default tenant.
    tenant_id = body.get("tenant_id") or getattr(envelope, "tenant_id", None) or "default"
    parent_id = body.get("parent_instance_id")
    parent_state = body.get("return_state") or body.get("state")
    if await links.running_for(parent_id, parent_state) is not None:
        return None
    child_key = body.get("subworkflow_key")
    import inspect
    wd = None
    if hasattr(definitions, "latest"):  # pragma: no branch
        kw = {}
        try:
            if "tenant_id" in inspect.signature(definitions.latest).parameters:
                kw["tenant_id"] = tenant_id
        except (TypeError, ValueError) as exc:  # pragma: no cover
            import logging
            logging.getLogger(__name__).debug("definition signature lookup failed: %s", exc)
        wd = definitions.latest(child_key, **kw)
    if wd is None:
        return None
    from flowforge.ids import new_id
    from flowforge.engine import new_instance
    child_id = new_id()
    context = dict(body.get("input") or {})
    context["__subworkflow_depth__"] = int(body.get("depth", 0) or 0) + 1
    context["__parent_instance_id__"] = parent_id
    child = new_instance(wd, instance_id=child_id, initial_context=context)
    await instances.create_instance(child, workflow_def=wd, tenant_id=tenant_id)
    await links.insert(
        parent_instance_id=parent_id, parent_def_key=body.get("parent_def_key", ""),
        child_instance_id=child_id, child_def_key=child_key,
        child_def_version=wd.version, tenant_id=tenant_id,
        state=parent_state,
    )
    if audit is not None:
        try:
            from flowforge.ports.types import AuditEvent
            await audit.record(AuditEvent(kind="subworkflow.started", subject_kind="instance", subject_id=child_id, tenant_id=tenant_id, actor_user_id=None, payload={"parent": parent_id}))
        except Exception as exc:  # pragma: no cover
            import logging
            logging.getLogger(__name__).debug("subworkflow.started audit failed: %s", exc)
    return child_id


async def on_child_terminal(child, *, instances, links, definitions, now, audit=None):
    """Handle a child reaching a terminal state (U3-5)."""
    from flowforge.ports.types import AuditEvent

    link = await links.for_child(child.id)
    if link is None or link.status != "running":
        return None
    if child.state == "terminal_success":
        event = "subworkflow_complete"
        payload = {"child_instance_id": child.id}
        status = "completed"
    elif child.state == "terminal_fail":
        event = "subworkflow_failed"
        payload = {"child_instance_id": child.id, "reason": "child_failed"}
        status = "failed"
    else:
        return None
    await links.set_status(link.id, status)
    if audit is not None:
        try:
            await audit.record(AuditEvent(kind=f"subworkflow.{status}", subject_kind="instance", subject_id=child.id, tenant_id=child.tenant_id if hasattr(child, "tenant_id") else "default", actor_user_id=None, payload=payload))
        except Exception as exc:  # pragma: no cover
            import logging
            logging.getLogger(__name__).debug("subworkflow terminal audit failed: %s", exc)
    return {"event": event, "payload": payload, "parent_instance_id": link.parent_instance_id}


async def handle_subworkflow_close(envelope, *, instances, links, now):
    """Apply a parent close policy to the child (U3-5)."""
    body = getattr(envelope, "body", {}) or {}
    # The engine carries tenancy on the envelope; older hosts put it in the
    # body. Prefer the envelope so children never land in the default tenant.
    tenant_id = body.get("tenant_id") or getattr(envelope, "tenant_id", None) or "default"
    parent_id = body.get("parent_instance_id")
    parent_state = body.get("state") or body.get("return_state")
    link = await links.running_for(parent_id, parent_state)
    if link is None:
        return None
    policy = body.get("close_policy", "request_cancel")
    if policy == "terminate":  # pragma: no branch
        child = await instances.get_for_tenant(link.child_instance_id, tenant_id=tenant_id)
        if child is not None:
            child.state = "terminal_fail"
            await instances.put(child, tenant_id=tenant_id)
        await links.set_status(link.id, "cancelled")
    elif policy == "abandon":
        await links.set_status(link.id, "cancelled")
    return policy
