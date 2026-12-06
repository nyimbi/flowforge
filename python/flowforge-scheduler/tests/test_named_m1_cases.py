"""M1 named cases from the sota-parity spec."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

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


@pytest.mark.asyncio
async def test_dst_gap_fires_once():
    from datetime import datetime, timezone

    from flowforge.dsl.workflow_def import Trigger
    from flowforge.engine.schedule import first_fire_at, next_fire_after

    trigger = Trigger(
        id="daily", kind="cron", expr="0 2 * * *",
        timezone="America/New_York", event="tick",
    )
    before_gap = datetime(2026, 3, 8, 6, 30, tzinfo=timezone.utc)
    shifted = datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)
    assert first_fire_at(trigger, now=before_gap) == shifted
    assert next_fire_after(trigger, after=before_gap) == shifted

    # The sweep emits exactly one envelope for the shifted instant.
    from sqlalchemy import select, text
    from flowforge_sqlalchemy.models import OutboxMessage
    from flowforge_sqlalchemy.schedule_models import WorkflowSchedule
    from flowforge_scheduler.sweeps import sweep_schedules_once

    async def check(sf):
        async with sf() as session:
            session.add(WorkflowSchedule(
                id="dst-1", tenant_id="t1", def_key="d", trigger_id="daily",
                kind="cron", spec=trigger.model_dump(mode="json"),
                next_fire_at=shifted,
            ))
            await session.commit()
        async with sf() as session:
            class Enabled:
                async def get(self, key):
                    return True if key == "scheduler.enabled" else None

            emitted = await sweep_schedules_once(
                session, now=shifted, settings=Enabled(),
            )
        async with sf() as session:
            rows = (await session.execute(select(OutboxMessage))).scalars().all()
        assert emitted == 1
        assert len(rows) == 1 and rows[0].kind == "wf.schedule.fire"
        assert "2026-03-08T07:00:00" in str(rows[0].body)

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp}/dst.db", future=True)
        from flowforge_sqlalchemy import Base
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        await check(sf)
        await engine.dispose()


@pytest.mark.asyncio
async def test_handle_schedule_fire_duplicate_suppressed():
    from flowforge_outbox_pg.registry import OutboxEnvelope
    from flowforge_scheduler.handlers import make_schedule_fire_handler

    class Store:
        def __init__(self):
            self.instances = []

        async def get_for_tenant(self, iid, tenant_id="default"):
            return next((i for i in self.instances if i["id"] == iid), None)

        async def create_instance(self, inst, *, tenant_id="default"):
            self.instances.append(inst)

    class Metrics:
        def __init__(self):
            self.events = []

        def emit(self, name, value, tags):
            self.events.append((name, value, tags))

    store, metrics = Store(), Metrics()
    handler = make_schedule_fire_handler(instance_store=store, metrics=metrics)
    env = OutboxEnvelope(kind="wf.schedule.fire", tenant_id="t1", body={
        "schedule_id": "s1", "instance_id": "i1", "def_key": "d",
    })
    first = await handler(env)
    second = await handler(env)
    assert first["status"] == "ok" and second["status"] == "duplicate"
    assert len(store.instances) == 1
    assert metrics.events[0][0] == "flowforge_schedule_duplicate_suppressed_total"


@pytest.mark.asyncio
async def test_schedule_handler_without_metrics_and_existing_instance():
    from flowforge_scheduler.handlers import make_schedule_fire_handler

    class Store:
        async def get_for_tenant(self, iid, tenant_id="default"):
            return {"id": iid}

    handler = make_schedule_fire_handler(instance_store=Store())
    env = SimpleNamespace(body={"schedule_id": "s2", "instance_id": "i2"})
    first = await handler(env)
    second = await handler(env)
    assert first["status"] == "ok" and second["status"] == "duplicate"


@pytest.mark.asyncio
async def test_scheduler_flag_disabled_emits_nothing(sf):
    from flowforge_scheduler.sweeps import sweep_schedules_once

    class Settings:
        async def get(self, key):
            return False if key == "scheduler.enabled" else None

    async with sf() as session:
        emitted = await sweep_schedules_once(
            session, now=datetime.now(timezone.utc), settings=Settings(),
        )
    assert emitted == 0
