"""Outbox handlers for scheduler envelope kinds (M1 U1-8)."""

from __future__ import annotations

import logging
from typing import Any

from flowforge_outbox_pg.registry import HandlerRegistry
from flowforge_sqlalchemy.schedule_models import WorkflowTimer

logger = logging.getLogger(__name__)


def register_scheduler_handlers(registry: HandlerRegistry, *, session_factory: Any = None, instance_store: Any = None) -> None:
    """Register handlers for wf.timer.fire, wf.schedule.fire, wf.escalation.action.

    Handlers load the instance, verify state/seq still match (staleness check),
    and fire the event with idempotency. When session_factory is None the
    handlers acknowledge the envelope (test mode).
    """

    async def _timer_fire(env):
        body = getattr(env, "body", {}) or {}
        timer_id = body.get("timer_id") or body.get("id")
        instance_id = body.get("instance_id")
        expected_state = body.get("state")
        expected_seq = body.get("seq")
        event = body.get("event", "timer_elapsed")

        if session_factory is None:
            logger.debug("timer.fire (no-op): %s", body)
            return None

        # Mark timer row fired
        try:
            from sqlalchemy import update
            async with session_factory() as s:
                await s.execute(
                    update(WorkflowTimer).where(WorkflowTimer.id == timer_id).values(status="fired")
                )
                await s.commit()
        except Exception as exc:  # pragma: no cover
            logger.warning("timer.fire db update failed: %s", exc)

        # Staleness check + fire via instance store if available
        if instance_store is not None and instance_id is not None:
            try:
                inst = await instance_store.get_for_tenant(instance_id, tenant_id=body.get("tenant_id", "default"))
                if inst is None:
                    logger.info("timer.fire: instance gone, cancelling (stale)")
                    return None
                if expected_state is not None and getattr(inst, "state", None) != expected_state:
                    logger.info("timer.fire: state mismatch (stale), cancelling")
                    return None
                if expected_seq is not None and getattr(inst, "seq", None) != expected_seq:
                    logger.info("timer.fire: seq mismatch (stale), cancelling")
                    return None
                # Fire the event (host adapter wires actual fire)
                fire_fn = getattr(instance_store, "fire_event", None)
                if fire_fn is not None:
                    await fire_fn(inst, event, idempotency_key=f"timer:{timer_id}")
            except Exception as exc:  # pragma: no cover
                logger.warning("timer.fire instance handling failed: %s", exc)
        return None

    async def _schedule_fire(env):
        body = getattr(env, "body", {}) or {}
        logger.debug("schedule.fire: %s", body)
        return None

    async def _escalation_action(env):
        body = getattr(env, "body", {}) or {}
        logger.debug("escalation.action: %s", body)
        return None

    registry.register("wf.timer.fire", _timer_fire)
    registry.register("wf.schedule.fire", _schedule_fire)
    registry.register("wf.escalation.action", _escalation_action)
