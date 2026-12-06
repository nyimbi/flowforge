"""U5-8: per-state process metrics endpoint for instance detail."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.types import Principal
from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver, mount_routers, reset_state


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    now = datetime.now(timezone.utc)
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE workflow_instances (id TEXT PRIMARY KEY, tenant_id TEXT, "
            "def_key TEXT, def_version TEXT, subject_kind TEXT, state TEXT, "
            "terminal BOOLEAN, context JSON, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ)"
        ))
        await conn.execute(text(
            "CREATE TABLE workflow_metrics_rollup (tenant_id TEXT, bucket_start TIMESTAMPTZ, "
            "def_key TEXT, state TEXT, entered_count INTEGER, exited_count INTEGER, "
            "dwell_seconds_sum REAL, dwell_seconds_count INTEGER, breach_count INTEGER, "
            "failure_count INTEGER)"
        ))
        await conn.execute(text(
            "INSERT INTO workflow_instances VALUES "
            "('i1','t1','claim','1','s','review',false,'{}',:now,:now)"
        ), {"now": now})
        await conn.execute(text(
            "INSERT INTO workflow_metrics_rollup VALUES "
            "('t1',:now,'claim','review',100,100,360000,100,5,0), "
            "('t1',:now,'claim','done',50,50,180000,50,0,0), "
            "('t1',:old,'claim','review',10,10,99999,10,9,0)"
        ), {"now": now, "old": now - timedelta(days=10)})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def _client(sf):
    reset_state()
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=sf,
    )
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_process_returns_dwell_and_breach_rate(sf):
    async with await _client(sf) as client:
        response = await client.get("/ops/instances/i1/process")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["instance_id"] == "i1"
    rows = {row["state"]: row for row in body["items"]}
    assert rows["review"]["dwell_seconds"] == 3600.0
    assert rows["review"]["breach_rate"] == 5.0
    assert rows["done"]["dwell_seconds"] == 3600.0


async def test_process_unknown_instance(sf):
    async with await _client(sf) as client:
        response = await client.get("/ops/instances/missing/process")
    assert response.status_code == 404


async def test_process_without_session_factory_returns_empty():
    from fastapi import FastAPI
    from flowforge_fastapi.ops_router import build_ops_router

    app = FastAPI()
    app.include_router(build_ops_router())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ops/instances/i1/process")
    assert response.status_code == 200 and response.json()["items"] == []
