"""Sub-workflow links (M3)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UuidStr


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# Host-side chain bound (W-07). The engine has its own hard ceiling; this
# host limit lets a sixth spawn be refused cleanly so the parent can take
# its ``subworkflow_failed`` transition with reason ``depth_exceeded``.
MAX_SUBWORKFLOW_DEPTH = 5


class WorkflowInstanceLink(Base):
    __tablename__ = "workflow_instance_links"

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    parent_instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    child_instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    parent_def_key: Mapped[str] = mapped_column(String(255), nullable=False)
    child_def_key: Mapped[str] = mapped_column(String(255), nullable=False)
    child_def_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    closed_at: Mapped[datetime | None] = mapped_column(
        __import__("sqlalchemy").DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        Index(
            "uq_wil_one_running", "parent_instance_id", "state",
            unique=True, postgresql_where=__import__("sqlalchemy").text(
                "status = 'running'"
            ),
        ),
    )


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
                tenant_id=tenant_id, child_instance_id=child_instance_id, state=state, parent_def_key=parent_def_key,
                child_def_key=child_def_key, child_def_version=child_def_version,
                status=status,
            )
            s.add(link)
            await s.commit()
            await s.refresh(link)
            return link

    async def set_closed(self, link_id, closed_at=None):
        async with self._sf() as s:
            link = await s.get(WorkflowInstanceLink, link_id)
            if link is not None:
                link.closed_at = closed_at or _utcnow()
                await s.commit()

    async def set_status(self, link_id, status, result=None):
        async with self._sf() as s:
            link = await s.get(WorkflowInstanceLink, link_id)
            if link is not None:
                link.status = status
                await s.commit()


async def handle_subworkflow_start(envelope, *, instances, definitions, links, now, audit=None, settings=None):
    """Spawn a child and record the link (U3-5)."""
    body = getattr(envelope, "body", {}) or {}
    # The engine carries tenancy on the envelope; older hosts put it in the
    # body. Prefer the envelope so children never land in the default tenant.
    tenant_id = body.get("tenant_id") or getattr(envelope, "tenant_id", None) or "default"
    parent_id = body.get("parent_instance_id")
    parent_state = body.get("return_state") or body.get("state")
    if settings is not None:
        enabled = await settings.get("subworkflows.enabled")
        if enabled is False:
            if audit is not None:
                try:
                    from flowforge.ports.types import AuditEvent
                    await audit.record(AuditEvent(
                        kind="subworkflow.failed", subject_kind="instance",
                        subject_id=parent_id or "", tenant_id=tenant_id,
                        actor_user_id=None, payload={"reason": "disabled"},
                    ))
                except Exception as exc:  # pragma: no cover
                    import logging
                    logging.getLogger(__name__).debug("disabled audit failed: %s", exc)
            return {"status": "refused", "reason": "disabled",
                    "parent_instance_id": parent_id}
    if await links.running_for(parent_id, parent_state) is not None:
        return None
    depth = int(body.get("depth", 0) or 0)
    # The engine puts the *child* depth on the envelope; legacy hosts omit it
    # and pass the parent depth, in which case the child is one level deeper.
    child_depth = depth if "depth" in body else depth + 1
    if child_depth > MAX_SUBWORKFLOW_DEPTH:
        # No child row and no link: the caller fires ``subworkflow_failed``
        # with reason ``depth_exceeded`` on the parent (U3-5 test 9).
        if audit is not None:
            try:
                from flowforge.ports.types import AuditEvent
                await audit.record(AuditEvent(
                    kind="subworkflow.failed", subject_kind="instance",
                    subject_id=parent_id or "", tenant_id=tenant_id,
                    actor_user_id=None, payload={"reason": "depth_exceeded"},
                ))
            except Exception as exc:  # pragma: no cover
                import logging
                logging.getLogger(__name__).debug("depth audit failed: %s", exc)
        return {"status": "refused", "reason": "depth_exceeded", "parent_instance_id": parent_id}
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
    context["__subworkflow_depth__"] = child_depth
    context["__parent_instance_id__"] = parent_id
    context["__subworkflow_output_mapping__"] = dict(body.get("output_mapping") or {})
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
        if audit is not None:
            try:
                await audit.record(AuditEvent(
                    kind="subworkflow.late_completion", subject_kind="instance",
                    subject_id=child.id,
                    tenant_id=child.tenant_id if hasattr(child, "tenant_id") else "default",
                    actor_user_id=None, payload={"child_instance_id": child.id},
                ))
            except Exception as exc:  # pragma: no cover
                import logging
                logging.getLogger(__name__).debug("late completion audit failed: %s", exc)
        return None
    if child.state == "terminal_success":
        event = "subworkflow_complete"
        payload = {"child_instance_id": child.id,
                   "output": _mapped_outputs(child)}
        status = "completed"
    elif child.state == "terminal_fail":
        event = "subworkflow_failed"
        payload = {"child_instance_id": child.id, "reason": "child_failed",
                   "output": _mapped_outputs(child)}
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


def _mapped_outputs(child) -> dict[str, Any]:
    """Extract parent-bound output values from the child context."""
    context = getattr(child, "context", None) or {}
    mapping = context.get("__subworkflow_output_mapping__") or {}
    out: dict[str, Any] = {}
    for parent_key, child_path in mapping.items():
        value: Any = context
        for part in str(child_path).removeprefix("context.").split("."):
            value = value.get(part) if isinstance(value, dict) else None
        out[parent_key] = value
    return out


async def handle_subworkflow_close(
    envelope, *, instances, links, now, audit=None, fire_event=None,
):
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
    child = None
    if policy == "terminate" or (policy == "request_cancel" and fire_event is not None):
        child = await instances.get_for_tenant(link.child_instance_id, tenant_id=tenant_id)
    if policy == "terminate":
        if child is not None:
            child.state = "terminal_fail"
            await instances.put(child, tenant_id=tenant_id)
        await links.set_status(link.id, "cancelled")
        await links.set_closed(link.id, now)
    elif policy == "request_cancel":
        if child is not None and fire_event is not None:
            await fire_event(
                child.id, "parent_cancelled",
                idempotency_key=f"sub:cancel:{link.id}", tenant_id=tenant_id,
            )
        # The link stays running until the child's terminal state arrives.
    elif policy == "abandon":
        await links.set_status(link.id, "cancelled")
        await links.set_closed(link.id, now)
    if audit is not None:
        try:
            from flowforge.ports.types import AuditEvent
            await audit.record(AuditEvent(
                kind=f"subworkflow.{policy}", subject_kind="instance",
                subject_id=link.child_instance_id, tenant_id=tenant_id,
                actor_user_id=None, payload={"parent_instance_id": parent_id or ""},
            ))
        except Exception as exc:  # pragma: no cover
            import logging
            logging.getLogger(__name__).debug("close audit failed: %s", exc)
    return policy


async def handle_subworkflow_fail_local(envelope, *, now, audit=None):
    """Record a local spawn refusal so the parent can fire ``subworkflow_failed``.

    The engine emits ``wf.subworkflow.fail_local`` when the depth limit is
    hit; no child row exists. The host turns it into the parent event (U3-5).
    """
    body = getattr(envelope, "body", {}) or {}
    tenant_id = body.get("tenant_id") or getattr(envelope, "tenant_id", None) or "default"
    reason = body.get("reason", "depth_exceeded")
    if audit is not None:
        try:
            from flowforge.ports.types import AuditEvent
            await audit.record(AuditEvent(
                kind="subworkflow.failed", subject_kind="instance",
                subject_id=body.get("parent_instance_id", ""),
                tenant_id=tenant_id, actor_user_id=None,
                payload={"reason": reason},
            ))
        except Exception as exc:  # pragma: no cover
            import logging
            logging.getLogger(__name__).debug("fail_local audit failed: %s", exc)
    return {"event": "subworkflow_failed", "payload": {"reason": reason}}
