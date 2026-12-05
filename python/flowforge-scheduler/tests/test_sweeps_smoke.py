from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.schedule_models import WorkflowSchedule
from flowforge_scheduler.sweeps import sweep_schedules


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_sweep_empty(sf):
    async with sf() as s:
        now = datetime.now(timezone.utc)
        res = await sweep_schedules(s, now)
        assert res == []
