from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone, timedelta
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_outbox_pg.registry import HandlerRegistry, OutboxEnvelope
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowTimer, WorkflowSchedule, WorkflowEscalationRun
from flowforge_scheduler.handlers import make_timer_fire_handler, register_scheduler_handlers, _mark_timer_fired
from flowforge_scheduler.sweeps import sweep_timers, sweep_schedules_once
from flowforge_scheduler.service import SchedulerService
from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


class FakeInst:
    def __init__(self, state="a", seq=1):
        self.id = "i1"
        self.state = state
        self.seq = seq


class FakeStore:
    def __init__(self, inst):
        self.inst = inst

    async def get_for_tenant(self, iid, tenant_id="default"):
        return self.inst


class FakeRegistry:
    def def_for(self, iid):
        return ("d", "1")

    def get(self, key, ver):
        return "wd"


@pytest.mark.asyncio
async def test_mark_timer_fired(sf):
    async with sf() as s:
        s.add(WorkflowTimer(id="t1", tenant_id="t1", instance_id="i1", state="a", seq=1, kind="timer", event="timer_elapsed"))
        await s.commit()
    await _mark_timer_fired(sf, "t1")
    async with sf() as s:
        row = await s.get(WorkflowTimer, "t1")
        assert row.status == "fired"


@pytest.mark.asyncio
async def test_handler_no_instance_store():
    handler = make_timer_fire_handler()
    await handler(OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1"}, correlation_id="i1"))


@pytest.mark.asyncio
async def test_handler_seq_mismatch():
    handler = make_timer_fire_handler(instance_store=FakeStore(FakeInst(seq=2)))
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "a", "seq": 1}, correlation_id="i1")
    await handler(env)


@pytest.mark.asyncio
async def test_handler_with_registry_and_fire():
    fired = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired.append((wd, event))

    handler = make_timer_fire_handler(instance_store=FakeStore(FakeInst()), registry=FakeRegistry(), fire_fn=fire_fn)
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "a", "seq": 1, "event": "timer_elapsed"}, correlation_id="i1")
    await handler(env)
    assert fired == [("wd", "timer_elapsed")]


@pytest.mark.asyncio
async def test_register_scheduler_handlers():
    r = HandlerRegistry()
    register_scheduler_handlers(r)
    await r.dispatch(OutboxEnvelope(kind="wf.schedule.fire", tenant_id="t1", body={}, correlation_id="x"))
    await r.dispatch(OutboxEnvelope(kind="wf.escalation.action", tenant_id="t1", body={}, correlation_id="x"))


@pytest.mark.asyncio
async def test_sweep_timers_with_rows(sf):
    now = datetime.now(timezone.utc)
    async with sf() as s:
        s.add(WorkflowTimer(id="t2", tenant_id="t1", instance_id="i1", state="a", seq=1, kind="timer", event="timer_elapsed", due_at=now - timedelta(minutes=1)))
        await s.commit()
    async with sf() as s:
        rows = await sweep_timers(s, now)
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_sweep_schedules_bad_spec(sf):
    now = datetime.now(timezone.utc)
    async with sf() as s:
        s.add(WorkflowSchedule(id="s2", tenant_id="t1", def_key="d", trigger_id="x", kind="cron", spec={"bad": 1}, next_fire_at=now - timedelta(minutes=1)))
        await s.commit()
    async with sf() as s:
        n = await sweep_schedules_once(s, now=now)
    assert n == 1


@pytest.mark.asyncio
async def test_service_prior_runs_and_no_outbox(sf):
    esc = Escalation(trigger=EscalationTrigger(kind="sla_breach", state="a"), actions=[EscalationAction(kind="fire_event", template="go")], level=1, repeat=True, cooldown_seconds=0)
    due = datetime.now(timezone.utc)
    async with sf() as s:
        s.add(WorkflowEscalationRun(id="r1", tenant_id="t1", instance_id="i1", state="a", seq=1, escalation_id="esc-1", run_no=1, fired_at=due - timedelta(hours=1)))
        await s.commit()
    svc = SchedulerService(sf)  # no outbox
    n = await svc.run_escalations(instance_id="i1", state="a", seq=1, trigger_kind="sla_breach", breach_due_at=due, now=due, escalations=[esc], tenant_id="t1")
    assert n == 1


@pytest.mark.asyncio
async def test_handler_no_registry_no_fire_fn():
    handler = make_timer_fire_handler(instance_store=FakeStore(FakeInst()))
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "a", "seq": 1}, correlation_id="i1")
    await handler(env)


@pytest.mark.asyncio
async def test_service_with_outbox_fire_event(sf):
    class Outbox:
        def __init__(self):
            self.sent = []

        async def dispatch(self, env):
            self.sent.append(env)

    esc = Escalation(trigger=EscalationTrigger(kind="sla_breach", state="a"), actions=[EscalationAction(kind="fire_event", template="go")], level=1)
    due = datetime.now(timezone.utc)
    outbox = Outbox()
    svc = SchedulerService(sf, outbox=outbox)
    n = await svc.run_escalations(instance_id="i1", state="a", seq=1, trigger_kind="sla_breach", breach_due_at=due, now=due, escalations=[esc], tenant_id="t1")
    assert n == 1 and outbox.sent


@pytest.mark.asyncio
async def test_handler_registry_no_pair():
    class EmptyRegistry:
        def def_for(self, iid):
            return None

        def get(self, key, ver):
            return None

    fired = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired.append(wd)

    handler = make_timer_fire_handler(instance_store=FakeStore(FakeInst()), registry=EmptyRegistry(), fire_fn=fire_fn)
    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={"instance_id": "i1", "state": "a", "seq": 1}, correlation_id="i1")
    await handler(env)
    assert fired == [None]


@pytest.mark.asyncio
async def test_service_null_fired_at(sf):
    esc = Escalation(trigger=EscalationTrigger(kind="sla_breach", state="a"), actions=[EscalationAction(kind="notify")], level=1)
    due = datetime.now(timezone.utc)
    async with sf() as s:
        s.add(WorkflowEscalationRun(id="r2", tenant_id="t1", instance_id="i2", state="a", seq=1, escalation_id="esc-x", run_no=1, fired_at=None))
        await s.commit()
    svc = SchedulerService(sf)
    n = await svc.run_escalations(instance_id="i2", state="a", seq=1, trigger_kind="sla_breach", breach_due_at=due, now=due, escalations=[esc], tenant_id="t1")
    assert n == 1
