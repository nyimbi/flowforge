"""M7 end-to-end: worker -> real transactional call store -> outbox events (scratch Postgres)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from flowforge.ports.ai import AiResult, AiUsage
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.ai_call_models import AiCall
from flowforge_sqlalchemy.models import OutboxMessage
from flowforge_ai.call_store import SqlAlchemyAiCallStore
from flowforge_ai.worker import handle_ai_call, tenant_key

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


class Settings:
    async def get(self, key):
        values = {
            tenant_key("t1", "enabled"): True,
            tenant_key("t1", "model_allow_list"): ["claude-sonnet-5-5"],
            tenant_key("t1", "pricing"): {"claude-sonnet-5-5": {"input_per_mtok": 1, "output_per_mtok": 1}},
            tenant_key("t1", "budget_usd_month"): 100,
        }
        return values.get(key)


class FakeAi:
    def __init__(self):
        self.calls = 0

    async def complete(self, request):
        self.calls += 1
        return AiResult(text='{"score":1}', usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)


BODY = {
    "tenant_id": "t1", "instance_id": "i1", "seq": 1, "state": "review",
    "model": "claude-sonnet-5-5", "call_id": "c1", "prompt_template": "hello {{x}}",
    "values": {"x": 1}, "max_tokens": 10, "max_cost_usd": 100, "retries": 0,
}


async def _scratch():
    import uuid
    name = f"ff_wk_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(PG_URL)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    target = urlunsplit((parts.scheme, parts.netloc, f"/{name}", "", ""))
    ae = create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))
    async with ae.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await ae.dispose()
    te = create_async_engine(target.replace("postgresql://", "postgresql+asyncpg://"))
    return te, name


async def _drop(admin_eng, name):
    async with admin_eng.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": name})
        await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
    await admin_eng.dispose()


def _admin_engine():
    parts = urlsplit(PG_URL)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    return create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))


@pytest.mark.asyncio
async def test_worker_fires_ai_result_on_pg():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        store = SqlAlchemyAiCallStore(sf)
        fake_ai = FakeAi()
        r = await handle_ai_call(SimpleNamespace(body=BODY), ai=fake_ai, settings=Settings(), db=store)
        assert r["status"] == "succeeded"
        assert fake_ai.calls == 1
        async with sf() as s:
            calls = (await s.execute(select(AiCall))).scalars().all()
            events = (await s.execute(select(OutboxMessage))).scalars().all()
        assert len(calls) == 1 and calls[0].status == "succeeded"
        assert len(events) == 1 and events[0].kind == "wf.ai.result"
    finally:
        await engine.dispose()
        await _drop(_admin_engine(), name)


@pytest.mark.asyncio
async def test_worker_review_fires_human_task_on_pg():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        store = SqlAlchemyAiCallStore(sf)
        r = await handle_ai_call(SimpleNamespace(body={**BODY, "review": True}), ai=FakeAi(), settings=Settings(), db=store)
        assert r["status"] == "awaiting_review"
        async with sf() as s:
            events = (await s.execute(select(OutboxMessage))).scalars().all()
            calls = (await s.execute(select(AiCall))).scalars().all()
        assert len(calls) == 1
        assert len(events) == 1 and events[0].kind == "wf.human_task.create"
    finally:
        await engine.dispose()
        await _drop(_admin_engine(), name)


@pytest.mark.asyncio
async def test_worker_kill_switch_refuses_on_pg():
    engine, name = await _scratch()
    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        store = SqlAlchemyAiCallStore(sf)

        class DisabledSettings(Settings):
            async def get(self, key):
                if key == tenant_key("t1", "enabled"):
                    return False
                return await super().get(key)

        ai = FakeAi()
        r = await handle_ai_call(SimpleNamespace(body=BODY), ai=ai, settings=DisabledSettings(), db=store)
        assert r["reason"] == "disabled" and ai.calls == 0
        async with sf() as s:
            calls = (await s.execute(select(AiCall))).scalars().all()
            events = (await s.execute(select(OutboxMessage))).scalars().all()
        assert len(calls) == 1 and calls[0].status == "refused"
        assert events == []
    finally:
        await engine.dispose()
        await _drop(_admin_engine(), name)
