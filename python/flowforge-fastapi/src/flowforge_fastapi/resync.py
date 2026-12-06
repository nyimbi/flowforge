"""Live overview resync (M5 U5-4).

State changes fan out to the workflow WebSocket hub *and* to a bounded,
tenant-scoped buffer. The buffer lets the overview HTTP endpoint hand a
polling client the events it missed while disconnected; the hub still
drives live WebSocket subscribers.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from typing import Any

from .ws import WorkflowEventsHub


class ResyncStore:
    """Bounded per-topic buffer of recent state-change envelopes."""

    def __init__(self, maxlen: int = 100) -> None:
        assert maxlen > 0, "maxlen must be positive"
        self._maxlen = maxlen
        self._events: dict[str, deque[dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=maxlen)
        )
        self._lock = asyncio.Lock()

    async def record(self, topic: str, envelope: dict[str, Any]) -> None:
        async with self._lock:
            self._events[topic].append(envelope)

    async def drain(self, topic: str, max_events: int) -> list[dict[str, Any]]:
        """Return and remove up to *max_events* buffered envelopes."""
        bounded = max(0, max_events)
        async with self._lock:
            queue = self._events[topic]
            count = min(bounded, len(queue))
            return [queue.popleft() for _ in range(count)]


_store = ResyncStore()


def get_resync_store() -> ResyncStore:
    """Default process-local store; ``mount_routers`` overrides per app."""
    return _store


async def publish_state_change(
    hub: WorkflowEventsHub,
    *,
    tenant_id: str,
    instance_id: str,
    state: str,
    store: ResyncStore | None = None,
) -> int:
    """Publish a state-change envelope and buffer it for polling clients."""
    envelope: dict[str, Any] = {
        "kind": "wf.state_changed",
        "topic": f"state:{tenant_id}",
        "instance_id": instance_id,
        "state": state,
    }
    if store is not None:
        await store.record(envelope["topic"], envelope)
    return await hub.publish(envelope)


async def collect_resync(
    hub: WorkflowEventsHub, *, topic: str, max_events: int = 10
):
    """Subscribe to a topic and collect up to *max_events* live messages."""
    queue = await hub.subscribe()
    out = []
    try:
        while len(out) < max_events:
            try:
                env = await asyncio.wait_for(queue.get(), timeout=0.01)
            except (asyncio.TimeoutError, Exception):  # pragma: no branch
                break
            out.append(env)
    finally:
        await hub.unsubscribe(queue)
    return out


async def collect_resync_from_store(
    store: ResyncStore, *, topic: str, max_events: int
) -> list[dict[str, Any]]:
    """Endpoint-facing view: drain buffered envelopes for *topic*."""
    return await store.drain(topic, max_events)
