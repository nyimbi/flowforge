"""Live overview resync (M5 U5-4)."""

from __future__ import annotations

from typing import Any

from .ws import WorkflowEventsHub


async def publish_state_change(hub: WorkflowEventsHub, *, tenant_id: str, instance_id: str, state: str) -> int:
    """Publish a state-change envelope to the workflow stream (O-06)."""
    return await hub.publish({
        "kind": "wf.state_changed",
        "topic": f"state:{tenant_id}",
        "instance_id": instance_id,
        "state": state,
    })


async def collect_resync(hub: WorkflowEventsHub, *, topic: str, max_events: int = 10):
    """Subscribe to a topic and collect up to *max_events* resync messages."""
    import asyncio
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
