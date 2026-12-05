from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.ai_call_models import AiCall


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_ai_call_insert(sf):
    async with sf() as s:
        c = AiCall(id="00000000-0000-7000-8000-000000000020", tenant_id="t1", model="m", prompt_sha256="abc", output_text="hi")
        s.add(c)
        await s.commit()
        assert c.status == "ok"
