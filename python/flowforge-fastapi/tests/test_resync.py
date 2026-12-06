from __future__ import annotations

import pytest

from flowforge_fastapi.resync import collect_resync, publish_state_change
from flowforge_fastapi.ws import WorkflowEventsHub


@pytest.mark.asyncio
async def test_state_change_publish_and_resync():
    hub = WorkflowEventsHub()
    sub = await hub.subscribe()
    delivered = await publish_state_change(hub, tenant_id="t1", instance_id="i1", state="review")
    assert delivered >= 1
    out = []
    while not sub.empty():
        out.append(sub.get_nowait())
    await hub.unsubscribe(sub)
    assert out and out[0]["kind"] == "wf.state_changed"
    assert await collect_resync(hub, topic="state:t1") == []

    import asyncio

    async def emit():
        await asyncio.sleep(0)
        await hub.publish({"kind": "wf.state_changed", "topic": "state:t1"})

    task = asyncio.create_task(emit())
    got = await collect_resync(hub, topic="state:t1")
    await task
    assert got and got[0]["kind"] == "wf.state_changed"


@pytest.mark.asyncio
async def test_collect_empty():
    hub = WorkflowEventsHub()
    assert await collect_resync(hub, topic="state:t1") == []


@pytest.mark.asyncio
async def test_collect_respects_max_events():
    import asyncio
    hub = WorkflowEventsHub()

    async def emit():
        await asyncio.sleep(0)
        await hub.publish({"kind": "a"})
        await hub.publish({"kind": "b"})

    task = asyncio.create_task(emit())
    got = await collect_resync(hub, topic="state:t1", max_events=1)
    await task
    assert len(got) == 1
