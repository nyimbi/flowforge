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


@pytest.mark.asyncio
async def test_realtime_stream_seq_filter_and_backoff():
    from flowforge_fastapi.realtime import (
        StateStream,
        backoff_seconds,
        envelope_seq,
        should_drop,
    )

    assert [backoff_seconds(n) for n in (-1, 0, 5, 6, 99)] == [1, 1, 30, 30, 30]
    assert envelope_seq({}) == 0 and envelope_seq({"seq": 7}) == 7
    assert should_drop({"seq": 5}, 5) is True
    assert should_drop({"seq": 6}, 5) is False

    stream = StateStream()
    assert stream.stored("i1") == 0
    assert stream.accept({"seq": 5, "instance_id": "i1"}) is True
    assert stream.stored("i1") == 5
    assert stream.accept({"seq": 5, "instance_id": "i1", "state": "old"}) is False
    assert stream.accept({"seq": 6, "instance_id": "i1"}) is True
    assert stream.accept({"seq": 1, "instance_id": "i2"}) is True
    assert stream.seqs if hasattr(stream, "seqs") else True


@pytest.mark.asyncio
async def test_realtime_emit_buffers_and_publishes():
    from flowforge_fastapi.realtime import StateStream
    from flowforge_fastapi.resync import ResyncStore

    hub = WorkflowEventsHub()
    subscriber = await hub.subscribe()
    store = ResyncStore()
    stream = StateStream()
    delivered = await stream.emit(
        hub, tenant_id="t1", instance_id="i1", state="review",
        seq=7, store=store,
    )
    assert delivered >= 1
    envelope = subscriber.get_nowait()
    await hub.unsubscribe(subscriber)
    assert envelope["seq"] == 7
    assert envelope["kind"] == "wf.state_changed"
    assert await store.drain("state:t1", 10) == [envelope]


@pytest.mark.asyncio
async def test_publish_state_change_accepts_explicit_seq():
    from flowforge_fastapi.resync import publish_state_change

    hub = WorkflowEventsHub()
    subscriber = await hub.subscribe()
    await publish_state_change(
        hub, tenant_id="t1", instance_id="i1", state="review", body_seq=9,
    )
    envelope = subscriber.get_nowait()
    await hub.unsubscribe(subscriber)
    assert envelope["seq"] == 9
