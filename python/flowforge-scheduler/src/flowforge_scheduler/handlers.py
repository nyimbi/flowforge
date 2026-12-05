"""Outbox handlers for scheduler envelope kinds (M1 U1-8)."""

from __future__ import annotations

import logging
from typing import Any, Callable

from flowforge_outbox_pg.registry import HandlerRegistry
from flowforge_sqlalchemy.schedule_models import WorkflowTimer

logger = logging.getLogger(__name__)


async def _mark_timer_fired(session_factory, timer_id):
    if session_factory is None or not timer_id:
        return
    try:
        from sqlalchemy import update
        async with session_factory() as s:
            await s.execute(
                update(WorkflowTimer).where(WorkflowTimer.id == timer_id).values(status="fired")
            )
            await s.commit()
    except Exception as exc:  # pragma: no cover
        logger.warning("timer.fire db update failed: %s", exc)


def make_timer_fire_handler(*, session_factory=None, instance_store=None, fire_fn=None):
    async def _timer_fire(env):
        body = getattr(env, "body", {}) or {}
        timer_id = body.get("timer_id") or body.get("id")
        instance_id = body.get("instance_id")
        expected_state = body.get("state")
        expected_seq = body.get("seq")
        event = body.get("event", "timer_elapsed")
        tenant_id = body.get("tenant_id", "default")

        await _mark_timer_fired(session_factory, timer_id)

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
        if expected_state is not None and getattr(inst, "state", None) != expected_state:
            logger.info("timer.fire: state mismatch (stale)")
            return None
        if expected_seq is not None and getattr(inst, "seq", None) != expected_seq:
            logger.info("timer.fire: seq mismatch (stale)")
            return None
        if fire_fn is not None:
            try:
                await fire_fn(inst, event, idempotency_key=f"timer:{timer_id}")
            except Exception as exc:  # pragma: no cover
                logger.warning("timer.fire fire_fn failed: %s", exc)
        return None

    return _timer_fire


def register_scheduler_handlers(registry: HandlerRegistry, *, session_factory=None, instance_store=None, fire_fn=None) -> None:
    registry.register("wf.timer.fire", make_timer_fire_handler(session_factory=session_factory, instance_store=instance_store, fire_fn=fire_fn))

    async def _schedule_fire(env):
        body = getattr(env, "body", {}) or {}
        logger.debug("schedule.fire: %s", body)
        return None

    async def _escalation_action(env):
        body = getattr(env, "body", {}) or {}
        logger.debug("escalation.action: %s", body)
        return None

    registry.register("wf.schedule.fire", _schedule_fire)
    registry.register("wf.escalation.action", _escalation_action)
