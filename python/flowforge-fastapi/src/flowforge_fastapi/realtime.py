"""Publish engine state changes to the events hub from the outbox.

The engine writes a ``wf.state_changed`` envelope with every applied
transition, including those from timers, SLA escalations, and signals that
never pass through an HTTP route. Register :func:`state_change_handler` on the
outbox worker to stream them.

Messages match the HTTP route's ``instance.state_changed`` shape and carry
``seq``. A subscriber that also receives the HTTP route's direct publish can
drop the second copy by comparing ``(instance_id, seq)``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from flowforge.ports.types import OutboxEnvelope

from .ws import WorkflowEventsHub

STATE_CHANGED_KIND = "wf.state_changed"


def state_change_handler(hub: WorkflowEventsHub) -> Callable[[OutboxEnvelope], Awaitable[None]]:
	"""Return an outbox handler that publishes state-change envelopes to *hub*."""

	async def handle(envelope: OutboxEnvelope) -> None:
		if envelope.kind != STATE_CHANGED_KIND:
			return
		body: dict[str, Any] = envelope.body or {}
		await hub.publish({
			"type": "instance.state_changed",
			"instance_id": body["instance_id"],
			"def_key": body["def_key"],
			"def_version": body["def_version"],
			"from_state": body["from_state"],
			"to_state": body["to_state"],
			"event": body["event"],
			"transition_id": body["transition_id"],
			"terminal": body["terminal"],
			"seq": body["seq"],
			"actor_user_id": body.get("actor_user_id"),
			"tenant_id": envelope.tenant_id,
		})

	return handle


__all__ = ["STATE_CHANGED_KIND", "state_change_handler"]
