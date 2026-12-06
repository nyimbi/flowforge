from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge.ports.ai import AiResult, AiUsage
from flowforge_outbox_pg.registry import OutboxEnvelope
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.ai_call_handler import make_ai_call_handler
from flowforge_sqlalchemy.ai_call_models import AiCall


class FakeAi:
    async def complete(self, request):
        return AiResult(text="hello", usage=AiUsage(input_tokens=1, output_tokens=2), model=request.model)


@pytest_asyncio.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    yield sf
    await engine.dispose()


@pytest.mark.asyncio
async def test_ai_call_handler_records(sf):
    handler = make_ai_call_handler(session_factory=sf, ai_port=FakeAi())
    env = OutboxEnvelope(kind="wf.ai.call", tenant_id="t1", body={"tenant_id": "t1", "instance_id": None, "model": "m", "prompt": "hi"}, correlation_id="x")
    await handler(env)
    async with sf() as s:
        rows = (await s.execute(__import__("sqlalchemy").select(AiCall))).scalars().all()
        assert len(rows) == 1
        assert rows[0].status == "succeeded"
        assert rows[0].output_text == "hello"


@pytest.mark.asyncio
async def test_ai_call_handler_noop():
    from flowforge_outbox_pg.registry import OutboxEnvelope
    from flowforge_sqlalchemy.ai_call_handler import make_ai_call_handler
    handler = make_ai_call_handler(session_factory=None, ai_port=None)
    env = OutboxEnvelope(kind="wf.ai.call", tenant_id="t1", body={}, correlation_id="x")
    await handler(env)


@pytest.mark.asyncio
async def test_ai_call_handler_no_ai_port(sf):
    from flowforge_outbox_pg.registry import OutboxEnvelope
    from flowforge_sqlalchemy.ai_call_handler import make_ai_call_handler
    from sqlalchemy import select
    from flowforge_sqlalchemy.ai_call_models import AiCall

    handler = make_ai_call_handler(session_factory=sf, ai_port=None)
    env = OutboxEnvelope(kind="wf.ai.call", tenant_id="t1", body={"tenant_id": "t1", "prompt": "hi", "model": "m"}, correlation_id="x")
    await handler(env)
    async with sf() as s:
        rows = (await s.execute(select(AiCall))).scalars().all()
        assert len(rows) == 1
        assert rows[0].status == "refused"
