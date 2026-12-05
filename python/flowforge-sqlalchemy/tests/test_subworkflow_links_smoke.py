from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.subworkflow_links import WorkflowInstanceLink


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_link_insert(sf):
    async with sf() as s:
        link = WorkflowInstanceLink(
            id="00000000-0000-7000-8000-000000000030",
            parent_instance_id="00000000-0000-7000-8000-000000000031",
            child_instance_id="00000000-0000-7000-8000-000000000032",
            parent_def_key="parent", child_def_key="child", child_def_version="1",
        )
        s.add(link)
        await s.commit()
        assert link.status == "running"
