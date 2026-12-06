"""G-03: AI call row and event must commit together."""

from __future__ import annotations

import pytest
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.ai import AiResult, AiUsage
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.ai_call_models import AiCall
from flowforge_sqlalchemy.models import OutboxMessage
from flowforge_ai.call_store import SqlAlchemyAiCallStore


def _body():
    return {"tenant_id": "t1", "instance_id": "i1", "seq": 1, "state": "review",
            "model": "m", "call_id": "c1", "cost_usd": 0.01}


@pytest.mark.asyncio
async def test_call_and_event_commit_together():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    store = SqlAlchemyAiCallStore(sf)
    result = AiResult(text="{}", usage=AiUsage(input_tokens=1, output_tokens=1), model="m")
    await store.finish_call(_body(), {"score": 1}, "sha", result, 1, "wf.ai.result")
    async with sf() as s:
        calls = (await s.execute(__import__("sqlalchemy").select(AiCall))).scalars().all()
        events = (await s.execute(__import__("sqlalchemy").select(OutboxMessage))).scalars().all()
    assert len(calls) == 1 and len(events) == 1
    assert events[0].kind == "wf.ai.result"
    await engine.dispose()


@pytest.mark.asyncio
async def test_crash_between_row_and_event_rolls_back():
    """Simulate an event-insert failure: neither the call row nor the event remains."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)

    class BadStore(SqlAlchemyAiCallStore):
        async def finish_call(self, body, output, sha, result, attempts, event_kind):
            from flowforge.ids import new_id
            async with self._sf() as session:
                session.add(AiCall(
                    id=new_id(), tenant_id="t1", instance_id="i1", seq=1, state="review",
                    model="m", status="succeeded", prompt_sha256="sha",
                ))
                # Force a failure on the event write (NOT NULL violation).
                session.add(OutboxMessage(
                    id=new_id(), kind=event_kind, body={}, status="pending",
                ))
                await session.flush()
                await session.commit()

    result = AiResult(text="{}", usage=AiUsage(input_tokens=1, output_tokens=1), model="m")
    with pytest.raises(Exception):
        await BadStore(sf).finish_call(_body(), {}, "sha", result, 1, "wf.ai.result")
    async with sf() as s:
        calls = (await s.execute(__import__("sqlalchemy").select(AiCall))).scalars().all()
        events = (await s.execute(__import__("sqlalchemy").select(OutboxMessage))).scalars().all()
    assert calls == [] and events == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_spent_this_month_and_refusal():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    store = SqlAlchemyAiCallStore(sf)
    assert await store.spent_this_month("t1") == 0
    await store.record_refusal(_body(), "disabled")
    async with sf() as s:
        calls = (await s.execute(__import__("sqlalchemy").select(AiCall))).scalars().all()
    assert calls[0].status == "refused" and calls[0].reason == "disabled"
    await engine.dispose()


@pytest.mark.asyncio
async def test_record_success_compat_path():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    result = AiResult(text="{}", usage=AiUsage(input_tokens=1, output_tokens=1), model="m")
    await SqlAlchemyAiCallStore(sf).record_success(_body(), {}, "sha", result, 1)
    async with sf() as s:
        events = (await s.execute(__import__("sqlalchemy").select(OutboxMessage))).scalars().all()
    assert events[0].kind == "wf.ai.result"
    await engine.dispose()


@pytest.mark.asyncio
async def test_pg_atomicity_crash_rolls_back():
    import os
    from urllib.parse import urlsplit, urlunsplit
    url = os.environ.get("FLOWFORGE_TEST_PG_URL")
    if not url:
        pytest.skip("FLOWFORGE_TEST_PG_URL not set")
    import uuid
    name = f"ff_ai_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(url)
    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    target = urlunsplit((parts.scheme, parts.netloc, f"/{name}", "", ""))
    ae = create_async_engine(admin.replace("postgresql://", "postgresql+asyncpg://"))
    async with ae.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await ae.dispose()
    te = create_async_engine(target.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        async with te.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(te, expire_on_commit=False)
        result = AiResult(text="{}", usage=AiUsage(input_tokens=1, output_tokens=1), model="m")
        # A forced failure on the event insert must roll back the call row.
        class BadStore(SqlAlchemyAiCallStore):
            async def finish_call(self, body, output, sha, res, attempts, event_kind):
                from flowforge.ids import new_id
                async with self._sf() as session:
                    session.add(AiCall(id=new_id(), tenant_id="t1", instance_id="i1", seq=1,
                                       state="review", model="m", status="succeeded", prompt_sha256="sha"))
                    session.add(OutboxMessage(id=new_id(), kind=event_kind, body={}, status="pending"))
                    await session.flush()
                    await session.commit()

        with pytest.raises(Exception):
            await BadStore(sf).finish_call(_body(), {}, "sha", result, 1, "wf.ai.result")
        async with sf() as s:
            calls = (await s.execute(__import__("sqlalchemy").select(AiCall))).scalars().all()
            assert calls == []
    finally:
        await te.dispose()
        async with ae.connect() as conn:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": name})
            await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
        await ae.dispose()
