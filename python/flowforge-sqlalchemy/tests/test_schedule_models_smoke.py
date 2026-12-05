from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowSchedule, WorkflowTimer


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_schedule_insert(sf):
    async with sf() as s:
        sch = WorkflowSchedule(id="00000000-0000-7000-8000-000000000001", tenant_id="t1", def_key="d", trigger_id="tr", kind="cron", next_fire_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc))
        s.add(sch)
        await s.commit()
        assert sch.id is not None


@pytest.mark.asyncio
async def test_timer_insert(sf):
    async with sf() as s:
        t = WorkflowTimer(id="00000000-0000-7000-8000-000000000002", tenant_id="t1", instance_id="00000000-0000-7000-8000-000000000003", state="a", seq=1, kind="timer", event="timer_elapsed")
        s.add(t)
        await s.commit()
        assert t.status == "pending"
