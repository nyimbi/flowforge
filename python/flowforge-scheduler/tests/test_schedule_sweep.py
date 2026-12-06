from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.models import OutboxMessage
from flowforge_sqlalchemy.schedule_models import WorkflowSchedule


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_sweep_fires_due_row_once(sf):
    from flowforge_scheduler.sweeps import sweep_schedules_once

    now = datetime(2026, 6, 1, 2, 0, tzinfo=timezone.utc)
    spec = {"id": "nightly", "kind": "cron", "expr": "0 2 * * *", "timezone": "UTC"}
    async with sf() as s:
        s.add(WorkflowSchedule(id="00000000-0000-7000-8000-000000000001", tenant_id="t1", def_key="d", trigger_id="nightly", kind="cron", spec=spec, next_fire_at=now))
        await s.commit()

    async with sf() as s:
        n = await sweep_schedules_once(s, now=now)
    assert n == 1
    async with sf() as s:
        rows = (await s.execute(select(OutboxMessage))).scalars().all()
        assert len(rows) == 1
        assert rows[0].kind == "wf.schedule.fire"


@pytest.mark.asyncio
async def test_misfire_skip_advances_without_fire(sf):
    from flowforge_scheduler.sweeps import sweep_schedules_once

    now = datetime(2026, 6, 1, 3, 0, tzinfo=timezone.utc)
    due = now - timedelta(hours=1)
    spec = {
        "id": "nightly", "kind": "cron", "expr": "0 2 * * *",
        "timezone": "UTC", "misfire": "skip", "misfire_grace_seconds": 60,
    }
    async with sf() as s:
        s.add(WorkflowSchedule(
            id="00000000-0000-7000-8000-000000000002", tenant_id="t1",
            def_key="d", trigger_id="nightly", kind="cron", spec=spec,
            next_fire_at=due,
        ))
        await s.commit()
    async with sf() as s:
        emitted = await sweep_schedules_once(s, now=now)
    assert emitted == 0
    async with sf() as s:
        rows = (await s.execute(select(OutboxMessage))).scalars().all()
        advanced = (await s.execute(select(WorkflowSchedule))).scalar_one()
    assert rows == []
    assert advanced.next_fire_at.replace(tzinfo=timezone.utc) > now
