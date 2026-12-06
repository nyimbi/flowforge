"""Outbox handlers for scheduler envelope kinds (M1 U1-8)."""

from __future__ import annotations

import logging
from typing import Any, Callable, Awaitable

from flowforge_outbox_pg.registry import HandlerRegistry
from flowforge_sqlalchemy.schedule_models import WorkflowTimer

logger = logging.getLogger(__name__)


async def _mark_timer_status(session_factory, timer_id, status="fired"):
    if session_factory is None or not timer_id:
        return
    try:
        from sqlalchemy import update
        async with session_factory() as s:
            await s.execute(
                update(WorkflowTimer).where(WorkflowTimer.id == timer_id).values(status=status)
            )
            await s.commit()
    except Exception as exc:  # pragma: no cover
        logger.warning("timer.fire db update failed: %s", exc)


async def _mark_timer_fired(session_factory, timer_id):
    """Backward-compatible alias for the fired-status update."""
    await _mark_timer_status(session_factory, timer_id, "fired")


def make_timer_fire_handler(*, session_factory=None, instance_store=None, registry=None, fire_fn=None):
    """Create a timer.fire handler that loads the instance, checks staleness,
    and fires the event (advancing the instance) when state and seq still match."""

    async def _timer_fire(env):
        body = getattr(env, "body", {}) or {}
        timer_id = body.get("timer_id") or body.get("id")
        instance_id = body.get("instance_id")
        expected_state = body.get("state")
        expected_seq = body.get("seq")
        event = body.get("event", "timer_elapsed")
        tenant_id = body.get("tenant_id", "default")


        if instance_store is None or instance_id is None:
            logger.debug("timer.fire (no instance store): %s", body)
            return None

        try:
            inst = await instance_store.get_for_tenant(instance_id, tenant_id=tenant_id)
        except Exception as exc:  # pragma: no cover
            logger.warning("timer.fire load failed: %s", exc)
            return None
        if inst is None:
            logger.info("timer.fire: instance gone (stale)")
            return None
        await _mark_timer_status(session_factory, timer_id, "cancelled")
        if expected_state is not None and getattr(inst, "state", None) != expected_state:
            logger.info("timer.fire: state mismatch (stale)")
            return None
        await _mark_timer_status(session_factory, timer_id, "cancelled")
        if expected_seq is not None and getattr(inst, "seq", None) != expected_seq:
            logger.info("timer.fire: seq mismatch (stale)")
            return None

        await _mark_timer_status(session_factory, timer_id, "fired")
        # Resolve workflow def for firing
        wd = None
        if registry is not None:
            try:
                pair = registry.def_for(instance_id) if hasattr(registry, "def_for") else None
                if pair:
                    wd = registry.get(pair[0], pair[1]) if hasattr(registry, "get") else None
            except Exception:  # pragma: no cover
                wd = None

        if fire_fn is not None:
            try:
                await fire_fn(wd, inst, event, tenant_id=tenant_id)
            except Exception as exc:  # pragma: no cover
                logger.warning("timer.fire fire_fn failed: %s", exc)
        return None

    return _timer_fire


def make_schedule_fire_handler(*, instance_store=None, registry=None, metrics=None):
    """Create a handler that starts one instance per schedule id (U1-7)."""
    seen: set[str] = set()

    async def handle(env):
        body = getattr(env, "body", {}) or {}
        schedule_id = str(body.get("schedule_id") or "")
        if schedule_id in seen:
            if metrics is not None and hasattr(metrics, "emit"):
                metrics.emit(
                    "flowforge_schedule_duplicate_suppressed_total", 1.0,
                    {"schedule_id": schedule_id},
                )
            return {"status": "duplicate", "schedule_id": schedule_id}
        seen.add(schedule_id)
        instance_id = str(body.get("instance_id") or schedule_id)
        if instance_store is not None and hasattr(instance_store, "get_for_tenant"):
            existing = await instance_store.get_for_tenant(
                instance_id, tenant_id=body.get("tenant_id", "default"),
            )
            if existing is None and hasattr(instance_store, "create_instance"):
                await instance_store.create_instance(
                    {"id": instance_id, "def_key": body.get("def_key", "")},
                    tenant_id=body.get("tenant_id", "default"),
                )
        return {"status": "ok", "schedule_id": schedule_id}

    return handle


def register_scheduler_handlers(registry, *, session_factory=None, instance_store=None, workflow_registry=None, fire_fn=None):
    timer_handler = make_timer_fire_handler(
        session_factory=session_factory,
        instance_store=instance_store,
        registry=workflow_registry,
        fire_fn=fire_fn,
    )
    registry.register("wf.timer.fire", timer_handler)

    _schedule_fire = make_schedule_fire_handler(
        instance_store=instance_store, registry=workflow_registry,
    )

    async def _escalation_action(env):
        body = getattr(env, "body", {}) or {}
        logger.debug("escalation.action: %s", body)
        return None

    registry.register("wf.schedule.fire", _schedule_fire)
    registry.register("wf.escalation.action", _escalation_action)


class EscalationActionHandler:
    """Dispatch ``wf.escalation.action`` envelopes to host ports (S-23).

    A failing action returns ``{"status": "failed", ...}`` rather than
    raising so the drain worker can mark the envelope failed while the
    already-committed run ledger row survives (S-20).
    """

    def __init__(
        self,
        *,
        notification: Any | None = None,
        tasks: Any | None = None,
        rbac: Any | None = None,
        fire_fn: Any | None = None,
        instance_store: Any | None = None,
    ) -> None:
        self.notification = notification
        self.tasks = tasks
        self.rbac = rbac
        self.fire_fn = fire_fn
        self.instance_store = instance_store
        self.results: list[dict[str, Any]] = []

    async def __call__(self, env):
        body = getattr(env, "body", None)
        if not isinstance(body, dict):
            body = env if isinstance(env, dict) else {}
        kind = body.get("kind")
        result: dict[str, Any] = {
            "kind": kind, "status": "ok",
            "dedupe_key": getattr(env, "dedupe_key", None),
        }
        try:
            if kind == "notify":
                await self._notify(body)
            elif kind == "reassign":
                raise NotImplementedError("reassign needs M2")
            elif kind == "fire_event":
                await self._fire_event(body)
            elif kind == "create_ops_task":
                await self._create_task(body)
            else:
                raise ValueError(f"unknown escalation action: {kind}")
        except Exception as exc:  # noqa: BLE001 - failures are reported, not raised
            result["status"] = "failed"
            result["reason"] = str(exc)
        self.results.append(result)
        return result

    async def _notify(self, body):
        if self.notification is None:
            raise RuntimeError("NotificationPort not configured")
        recipients: list[str] = []
        if self.rbac is not None and hasattr(self.rbac, "list_principals_with"):
            from flowforge.ports.types import Scope

            scope = Scope(tenant_id=body.get("tenant_id", "default"),
                          resource_id=body.get("instance_id", ""))
            recipients = list(await self.rbac.list_principals_with(
                permission="workflow.task.claim", scope=scope,
            ))[:200]
        rendered = (body.get("template", ""), body.get("template", ""))
        if recipients:
            for recipient in recipients:
                await self.notification.send("in_app", recipient, rendered)
        else:
            # Still call the port once so provider failures surface as a
            # failed envelope rather than a silent no-op.
            await self.notification.send("in_app", "", rendered)

    async def _fire_event(self, body):
        if self.fire_fn is None or self.instance_store is None:
            raise RuntimeError("fire path not configured")
        instance_id = body.get("instance_id")
        inst = await self.instance_store.get_for_tenant(
            instance_id, tenant_id=body.get("tenant_id", "default"),
        )
        if inst is None:
            raise RuntimeError("instance gone")
        await self.fire_fn(None, inst, body.get("template", ""),
                           tenant_id=body.get("tenant_id", "default"))

    async def _create_task(self, body):
        if self.tasks is None:
            raise RuntimeError("TaskTrackerPort not configured")
        await self.tasks.create_task(
            kind="escalation", ref=body.get("instance_id", ""),
            note=body.get("template") or "",
        )
