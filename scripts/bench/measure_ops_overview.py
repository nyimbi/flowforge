"""Measure /api/overview p95 at 1M instances using ops_overview.sql.

Usage: FLOWFORGE_TEST_PG_URL=... uv run python scripts/bench/measure_ops_overview.py
"""

from __future__ import annotations

import asyncio
import os
import statistics
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.types import Principal
from flowforge_fastapi import (
    StaticPrincipalExtractor,
    StaticTenantResolver,
    mount_routers,
    reset_state,
)
from flowforge_fastapi.dashboard import make_dashboard_router

ROOT = Path(__file__).resolve().parents[2]
URL = os.environ["FLOWFORGE_TEST_PG_URL"]
parts = urlsplit(URL)
ADMIN = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))


def psql(url: str, *args: str) -> None:
    subprocess.run(["psql", url, "-q", *args], check=True)


async def main() -> None:
    name = f"ff_bench_{uuid.uuid4().hex[:10]}"
    psql(URL, "-c", f'CREATE DATABASE "{name}"')
    db_url = urlunsplit((parts.scheme, parts.netloc, "/" + name, "", ""))
    psql(db_url, "-f", str(ROOT / "scripts/bench/ops_overview.sql"))

    engine = create_async_engine(db_url.replace("postgresql://", "postgresql+asyncpg://"))
    async with engine.begin() as conn:
        for statement in (
            "EXPLAIN SELECT count(*) FROM workflow_instances "
            "WHERE tenant_id='t1' AND terminal=false",
        ):
            plan = (await conn.execute(__import__("sqlalchemy").text(statement))).scalars().all()
    print("PLAN:", " | ".join(plan)[:400])

    reset_state()
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=async_sessionmaker(engine, expire_on_commit=False),
    )
    app.include_router(make_dashboard_router(
        async_sessionmaker(engine, expire_on_commit=False),
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://bench"
    ) as client:
        first = await client.get("/flowforge/dashboard/api/overview")
        assert first.status_code == 200, first.text
        stats = first.json()["stats"]
        assert stats["total_instances"] == 1_000_000
        for _ in range(5):
            await client.get("/flowforge/dashboard/api/overview")
        timings = []
        for _ in range(50):
            start = time.perf_counter()
            response = await client.get("/flowforge/dashboard/api/overview")
            assert response.status_code == 200
            timings.append((time.perf_counter() - start) * 1000)
    p95 = sorted(timings)[47]
    print(f"M5 overview endpoint p95={p95:.2f}ms at 1,000,000 instances (target < 200ms)")
    print(f"stats={stats}")
    assert p95 < 200, f"p95 {p95:.2f}ms exceeds 200ms"
    await engine.dispose()
    psql(ADMIN, "-c", f'DROP DATABASE IF EXISTS "{name}"')


if __name__ == "__main__":
    asyncio.run(main())
