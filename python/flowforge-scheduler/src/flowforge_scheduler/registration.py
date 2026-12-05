"""Outbox handler registration for scheduler envelope kinds (M1 U1-8)."""

from __future__ import annotations

import logging
from typing import Any, Callable

from flowforge_outbox_pg.registry import HandlerRegistry

logger = logging.getLogger(__name__)


def register_scheduler_handlers(registry: HandlerRegistry, *, session_factory: Any = None) -> None:
    """Register handlers for wf.timer.fire, wf.schedule.fire, wf.escalation.action.

    Handlers are async; when session_factory is provided they update the
    corresponding DB rows (timer -> fired). Otherwise they acknowledge.
    """

    async def _timer_fire(env):
        logger.debug("timer.fire: %s", getattr(env, "body", {}))
        # Mark timer row fired if session_factory provided
        if session_factory is not None:
            try:
                from flowforge_sqlalchemy.schedule_models import WorkflowTimer
                from sqlalchemy import update
                async with session_factory() as s:
                    tid = (env.body or {}).get("instance_id")
                    await s.execute(
                        update(WorkflowTimer).where(WorkflowTimer.id == (env.body or {}).get("timer_id", "")).values(status="fired")
                    )
                    await s.commit()
            except Exception as exc:  # pragma: no cover
                logger.warning("timer.fire db update failed: %s", exc)
        return None

    async def _schedule_fire(env):
        logger.debug("schedule.fire: %s", getattr(env, "body", {}))
        return None

    async def _escalation_action(env):
        logger.debug("escalation.action: %s", getattr(env, "body", {}))
        return None

    registry.register("wf.timer.fire", _timer_fire)
    registry.register("wf.schedule.fire", _schedule_fire)
    registry.register("wf.escalation.action", _escalation_action)
