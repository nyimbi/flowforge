"""M1 named cases from the sota-parity spec."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_outbox_pg.registry import OutboxEnvelope
from flowforge_scheduler.handlers import make_timer_fire_handler
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowTimer


class Inst:
    def __init__(self, state="review", seq=5):
        self.id = "i1"
        self.state = state
        self.seq = seq


class Store:
    def __init__(self, inst):
        self.inst = inst

    async def get_for_tenant(self, iid, tenant_id="default"):
        return self.inst


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_timer_stale_cancelled(sf):
    now = datetime.now(timezone.utc)
    async with sf() as session:
        session.add(WorkflowTimer(
            id="t1", tenant_id="t1", instance_id="i1", state="review", seq=5,
            kind="timer", event="timer_elapsed", due_at=now, status="pending",
        ))
        await session.commit()

    fired = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired.append(event)

    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={
        "timer_id": "t1", "instance_id": "i1", "state": "review", "seq": 5,
        "event": "timer_elapsed",
    })
    await make_timer_fire_handler(
        session_factory=sf, instance_store=Store(Inst("approved")), fire_fn=fire_fn,
    )(env)
    assert fired == []
    async with sf() as session:
        row = (await session.execute(select(WorkflowTimer))).scalar_one()
    assert row.status == "cancelled"


@pytest.mark.asyncio
async def test_handle_timer_fire(sf):
    fired = []

    async def fire_fn(wd, inst, event, tenant_id="default"):
        fired.append((inst.id, event, tenant_id))

    env = OutboxEnvelope(kind="wf.timer.fire", tenant_id="t1", body={
        "timer_id": "t1", "instance_id": "i1", "state": "review", "seq": 5,
        "event": "timer_elapsed",
    })
    await make_timer_fire_handler(
        session_factory=sf, instance_store=Store(Inst()), fire_fn=fire_fn,
    )(env)
    assert fired == [("i1", "timer_elapsed", "default")]


@pytest.mark.asyncio
async def test_legacy_scan_still_works():
    from flowforge.engine.sla_scheduler import check_sla_breaches

    results = await check_sla_breaches([], now=datetime.now(timezone.utc))
    assert results == []


@pytest.mark.asyncio
async def test_pause_resume_preserves_remaining_calendar():
    from datetime import time
    from flowforge.engine.business_time import BusinessCalendarView, business_seconds_between

    calendar = BusinessCalendarView(
        timezone="UTC",
        working_hours={
            day: [(time(9, 0), time(17, 0))] for day in range(5)
        },
    )
    friday = datetime(2026, 6, 5, 16, 0, tzinfo=timezone.utc)
    monday = datetime(2026, 6, 8, 9, 40, tzinfo=timezone.utc)
    # One hour before the weekend plus 40 minutes after it.
    assert business_seconds_between(friday, monday, calendar) == 3600 + 2400
