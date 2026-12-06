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


# --- seq-based resync helpers (M5 U5-4) -----------------------------------

# 1, 2, 4, 8, 16, then 30 seconds forever (O-06).
BACKOFF_SECONDS: tuple[int, ...] = (1, 2, 4, 8, 16, 30)


def backoff_seconds(attempt: int) -> int:
    return BACKOFF_SECONDS[min(max(attempt, 0), len(BACKOFF_SECONDS) - 1)]


def envelope_seq(envelope: dict[str, Any]) -> int:
    return int(envelope.get("seq") or 0)


def should_drop(envelope: dict[str, Any], stored_seq: int) -> bool:
    """True when *envelope* was already applied (seq <= stored)."""
    return envelope_seq(envelope) <= stored_seq


class StateStream:
    """Tracks the last applied seq per instance and emits stream envelopes."""

    def __init__(self) -> None:
        self._last: dict[str, int] = {}

    def stored(self, instance_id: str) -> int:
        return self._last.get(instance_id, 0)

    def accept(self, envelope: dict[str, Any]) -> bool:
        """Apply *envelope* only when its seq is newer than the stored one."""
        instance_id = str(envelope.get("instance_id", ""))
        if should_drop(envelope, self.stored(instance_id)):
            return False
        self._last[instance_id] = envelope_seq(envelope)
        return True

    async def emit(
        self,
        hub: WorkflowEventsHub,
        *,
        tenant_id: str,
        instance_id: str,
        state: str,
        seq: int,
        store=None,
    ) -> int:
        """Publish a sequenced state change and optionally buffer it."""
        envelope: dict[str, Any] = {
            "type": "instance.state_changed",
            "kind": STATE_CHANGED_KIND,
            "topic": f"state:{tenant_id}",
            "instance_id": instance_id,
            "state": state,
            "seq": seq,
        }
        if store is not None:
            await store.record(envelope["topic"], envelope)
        return await hub.publish(envelope)


__all__ = [
    "BACKOFF_SECONDS",
    "STATE_CHANGED_KIND",
    "StateStream",
    "backoff_seconds",
    "envelope_seq",
    "should_drop",
    "state_change_handler",
]
