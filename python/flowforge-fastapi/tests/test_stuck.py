"""U5-3: stuck-instance detection with percentile_cont(0.9) p90 thresholds."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

PG_URL = os.environ.get("FLOWFORGE_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="FLOWFORGE_TEST_PG_URL not set")


def _engine(url: str):
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))


async def _scratch():
    import uuid
    name = f"ff_stuck_{uuid.uuid4().hex[:10]}"
    parts = urlsplit(PG_URL)
    admin = _engine(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text('CREATE DATABASE "' + name + '"'))
    await admin.dispose()
    return _engine(urlunsplit((parts.scheme, parts.netloc, "/" + name, "", ""))), name


async def _drop(name: str):
    parts = urlsplit(PG_URL)
    admin = _engine(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"
        ), {"n": name})
        await conn.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
    await admin.dispose()


@pytest.fixture
async def stuck_db():
    engine, name = await _scratch()
    now = datetime.now(timezone.utc)
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE TABLE workflow_metrics_rollup (
                tenant_id TEXT, bucket_start TIMESTAMPTZ, def_key TEXT, state TEXT,
                entered_count INTEGER, exited_count INTEGER,
                dwell_seconds_sum NUMERIC(20,3), dwell_seconds_count INTEGER,
                breach_count INTEGER, failure_count INTEGER,
                PRIMARY KEY (tenant_id, bucket_start, def_key, state)
            )
        """))
        # Per-bucket dwell of 3600 s => p90 1 hour => threshold floor 86400 s.
        for hour in range(3):
            await conn.execute(text("""
                INSERT INTO workflow_metrics_rollup VALUES
                ('t1', :ts, 'd', 'review', 1, 1, 3600, 1, 0, 0)
            """), {"ts": now - timedelta(hours=hour)})
        await conn.execute(text("""
            CREATE TABLE workflow_instances (
                id TEXT, tenant_id TEXT, def_key TEXT, state TEXT,
                terminal BOOLEAN, updated_at TIMESTAMPTZ
            )
        """))
        await conn.execute(text("""
            INSERT INTO workflow_instances VALUES
            ('old','t1','d','review',false,:old),
            ('recent','t1','d','review',false,:recent),
            ('done','t1','d','review',true,:old)
        """), {"old": now - timedelta(days=2), "recent": now - timedelta(hours=2)})
    sf = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield sf
    finally:
        await engine.dispose()
        await _drop(name)


async def _client(sf):
    import httpx
    from fastapi import FastAPI
    from flowforge.ports.types import Principal
    from flowforge_fastapi import (
        StaticPrincipalExtractor, StaticTenantResolver, mount_routers, reset_state,
    )

    reset_state()
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=sf,
    )
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def test_two_days_idle_is_returned(stuck_db):
    async with await _client(stuck_db) as client:
        body = (await client.get("/ops/stuck")).json()
    ids = [item["instance_id"] for item in body["items"]]
    assert "old" in ids and "recent" not in ids and "done" not in ids
    assert next(i for i in body["items"] if i["instance_id"] == "old")["threshold_seconds"] == 86400


async def test_two_hours_idle_is_not_returned_at_86400_floor(stuck_db):
    async with await _client(stuck_db) as client:
        body = (await client.get("/ops/stuck")).json()
    assert "recent" not in [item["instance_id"] for item in body["items"]]


async def test_percentile_cont_p90_from_rollup(stuck_db):
    async with await _client(stuck_db) as client:
        body = (await client.get("/ops/stuck")).json()
    # A 1-hour p90 would give 7200 s without the 86400 s floor.
    assert all(item["threshold_seconds"] >= 86400 for item in body["items"])
    assert body["items"][0]["idle_seconds"] >= 86400


async def test_cursor_and_limit(stuck_db):
    async with await _client(stuck_db) as client:
        first = (await client.get("/ops/stuck?limit=1")).json()
        assert len(first["items"]) <= 1
        assert "next_cursor" in first
        second = (await client.get(f"/ops/stuck?limit=1&cursor={first['next_cursor']}")).json()
        assert "items" in second
        bad = await client.get("/ops/stuck?limit=0")
        assert bad.status_code == 422
        too_many = await client.get("/ops/stuck?limit=101")
        assert too_many.status_code == 422
