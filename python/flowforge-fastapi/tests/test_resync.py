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


@pytest.mark.asyncio
async def test_resync_store_buffers_and_drains():
    from flowforge_fastapi.resync import (
        ResyncStore,
        collect_resync_from_store,
        get_resync_store,
    )

    assert get_resync_store() is not None
    store = ResyncStore(maxlen=2)
    env = {"kind": "wf.state_changed", "topic": "state:t1"}
    await store.record("state:t1", env)
    await store.record("state:t1", {**env, "instance_id": "i2"})
    await store.record("state:t1", {**env, "instance_id": "i3"})
    assert len(await store.drain("state:t1", 1)) == 1
    assert len(await collect_resync_from_store(store, topic="state:t1", max_events=5)) == 1
    assert await store.drain("state:t1", 5) == []
