"""Outbox handler registration for scheduler envelope kinds (M1 U1-8)."""

from __future__ import annotations

from flowforge_outbox_pg.registry import HandlerRegistry


def register_scheduler_handlers(registry: HandlerRegistry) -> None:
    """Register handlers for wf.timer.fire, wf.schedule.fire, wf.escalation.action.

    Handlers are minimal stubs that acknowledge the envelope; full
    instance-loading and staleness checks land with the I/O layer.
    """

    async def _timer_fire(env):
        return None

    async def _schedule_fire(env):
        return None

    async def _escalation_action(env):
        return None

    registry.register("wf.timer.fire", _timer_fire)
    registry.register("wf.schedule.fire", _schedule_fire)
    registry.register("wf.escalation.action", _escalation_action)
