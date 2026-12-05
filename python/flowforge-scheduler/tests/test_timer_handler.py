from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_outbox_pg.registry import OutboxEnvelope
from flowforge_scheduler.handlers import make_timer_fire_handler
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowTimer


class FakeInst:
    def __init__(self, iid, state, seq):
        self.id = iid
        self.state = state
        self.seq = seq


class FakeStore:
    def __init__(self, inst):
        self.inst = inst
        self.fired = []

    async def get_for_tenant(self, iid, tenant_id="default"):
        return self.inst

    async def fire_event(self, inst, event, idempotency_key=None):
        self.fired.append((inst.id, event, idempotency_key))


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_timer_fire_stale_state(sf):
    inst = FakeInst("i1", "review", 5)
    store = FakeStore(inst)
    fired_calls = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired_calls.append((inst.id, event))

    handler = make_timer_fire_handler(session_factory=sf, instance_store=store, fire_fn=fire_fn)
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "approved", "seq": 5, "event": "timer_elapsed"}, correlation_id="i1")
    await handler(env)
    assert fired_calls == []  # stale, not fired


@pytest.mark.asyncio
async def test_timer_fire_fires_when_matching(sf):
    inst = FakeInst("i1", "review", 5)
    store = FakeStore(inst)
    fired_calls = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired_calls.append((inst.id, event))

    handler = make_timer_fire_handler(session_factory=sf, instance_store=store, fire_fn=fire_fn)
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "review", "seq": 5, "event": "timer_elapsed"}, correlation_id="i1")
    await handler(env)
    assert len(fired_calls) == 1
    assert fired_calls[0] == ("i1", "timer_elapsed")


@pytest.mark.asyncio
async def test_timer_fire_instance_gone(sf):
    store = FakeStore(None)
    fired_calls = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired_calls.append((inst.id, event))

    handler = make_timer_fire_handler(session_factory=sf, instance_store=store, fire_fn=fire_fn)
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "review", "seq": 5, "event": "timer_elapsed"}, correlation_id="i1")
    await handler(env)
    assert fired_calls == []
