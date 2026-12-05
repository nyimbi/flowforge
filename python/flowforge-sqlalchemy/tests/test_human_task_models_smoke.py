from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.human_task_models import HumanTask


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_human_task_insert(sf):
    async with sf() as s:
        t = HumanTask(id="00000000-0000-7000-8000-000000000010", tenant_id="t1", instance_id="00000000-0000-7000-8000-000000000011", state="review", seq=1, title="Review")
        s.add(t)
        await s.commit()
        assert t.status == "open"
        assert t.version == 1
