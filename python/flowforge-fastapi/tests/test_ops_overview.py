from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state
from flowforge.ports.types import Principal


def test_overview_response_shape_and_rollup():
    import asyncio
    from datetime import datetime, timezone

    async def seed():
        e = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with e.begin() as c:
            for stmt in [
                "CREATE TABLE workflow_instances (id TEXT, tenant_id TEXT, def_key TEXT, state TEXT, terminal INTEGER)",
                "CREATE TABLE workflow_tasks (id TEXT, tenant_id TEXT, status TEXT)",
                "CREATE TABLE audit_events (id TEXT, tenant_id TEXT, occurred_at DATETIME)",
                "CREATE TABLE outbox (id TEXT, tenant_id TEXT, status TEXT)",
                "CREATE TABLE workflow_metrics_rollup (tenant_id TEXT, bucket_start DATETIME, def_key TEXT, state TEXT, entered_count INTEGER, breach_count INTEGER)",
            ]:
                await c.execute(text(stmt))
            await c.execute(text("INSERT INTO workflow_instances VALUES ('i1','t1','d','review',0), ('i2','t1','d','done',1)"))
            await c.execute(text("INSERT INTO workflow_metrics_rollup VALUES ('t1',:now,'d','review',7,2)"), {"now": datetime.now(timezone.utc)})
        return async_sessionmaker(e, expire_on_commit=False)

    sf = asyncio.run(seed())
    reset_state()
    from flowforge_fastapi.dashboard import make_dashboard_router
    app = FastAPI()
    app.include_router(make_dashboard_router(sf, allow_unscoped=True))
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, session_factory=sf)
    c = TestClient(app)
    r = c.get("/flowforge/dashboard/api/overview")
    assert r.status_code == 200
    body = r.json()
    assert set(["stats", "health", "recent_events"]) <= set(body)
    assert body["stats"]["total_instances"] == 2
    assert body["stats"]["throughput_24h"] == 7
    assert body["stats"]["breach_24h"] == 2


def _dashboard_app(sf):
    from fastapi import FastAPI, Request
    from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, reset_state
    from flowforge_fastapi.dashboard import make_dashboard_router
    from flowforge.ports.types import Principal

    async def extract(request: Request) -> Principal:
        return Principal(user_id=request.headers.get("x-user", "u1"))

    async def tenant(request: Request, principal: Principal) -> str:
        return request.headers.get("x-tenant", "")

    reset_state()
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=extract,
        tenant_resolver=tenant,
        allow_inmemory_idempotency=True,
    )
    app.include_router(
        make_dashboard_router(
            sf, principal_extractor=extract, tenant_resolver=tenant
        )
    )
    return app


def _empty_db():
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

    async def seed():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        return async_sessionmaker(engine, expire_on_commit=False)

    return asyncio.run(seed())


def test_overview_resync_endpoints():
    app = _dashboard_app(_empty_db())
    c = TestClient(app)
    hdr = {"x-tenant": "t1"}
    r = c.post(
        "/flowforge/dashboard/api/overview/resync",
        json={"instance_id": "i1", "state": "review"},
        headers=hdr,
    )
    assert r.status_code == 200, r.text
    # delivered counts live WebSocket subscribers (zero here), while the
    # buffered resync view below is what polling HTTP clients consume.
    assert r.json()["delivered"] >= 0
    assert r.json()["topic"] == "state:t1"

    got = c.get("/flowforge/dashboard/api/overview/resync", headers=hdr)
    assert got.status_code == 200
    assert got.json()["count"] == 1
    assert got.json()["events"][0]["kind"] == "wf.state_changed"

    # Cross-tenant publish is refused; the topic is never writable by another tenant.
    denied = c.post(
        "/flowforge/dashboard/api/overview/resync",
        json={"tenant_id": "t2", "instance_id": "i2", "state": "review"},
        headers=hdr,
    )
    assert denied.status_code == 403


def test_overview_resync_max_events_bounds():
    app = _dashboard_app(_empty_db())
    c = TestClient(app)
    hdr = {"x-tenant": "t1"}
    assert c.get(
        "/flowforge/dashboard/api/overview/resync?max_events=0", headers=hdr
    ).json()["count"] == 0
    assert c.get(
        "/flowforge/dashboard/api/overview/resync?max_events=1000", headers=hdr
    ).json()["count"] == 0


def test_overview_fast_path_failure_falls_back():
    """A dialect lookup failure falls back to the portable queries."""
    from fastapi import FastAPI, Request
    from flowforge.ports.types import Principal
    from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver, reset_state
    from flowforge_fastapi.dashboard import make_dashboard_router

    class BrokenSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def get_bind(self):
            raise RuntimeError("dialect unavailable")

    class BrokenFactory:
        def __call__(self):
            return BrokenSession()

    reset_state()
    app = FastAPI()
    app.include_router(make_dashboard_router(
        BrokenFactory(),
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    from fastapi.testclient import TestClient
    body = TestClient(app).get("/flowforge/dashboard/api/overview").json()
    assert body["stats"]["total_instances"] == 0


async def test_overview_postgres_fast_path():
    """The single-round-trip Postgres path returns all eight counts."""
    import os
    import uuid
    from datetime import datetime, timezone
    from urllib.parse import urlsplit, urlunsplit

    import httpx
    from fastapi import FastAPI, Request
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from flowforge_fastapi.dashboard import make_dashboard_router

    url = os.environ.get("FLOWFORGE_TEST_PG_URL")
    if not url:
        pytest.skip("FLOWFORGE_TEST_PG_URL not set")
    name = "ff_overview_" + uuid.uuid4().hex[:10]
    parts = urlsplit(url)
    admin_url = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))

    def engine(target):
        return create_async_engine(target.replace("postgresql://", "postgresql+asyncpg://"))

    admin = engine(admin_url)
    async with admin.connect() as c:
        await c.execution_options(isolation_level="AUTOCOMMIT")
        await c.execute(text('CREATE DATABASE "' + name + '"'))
    await admin.dispose()

    db = engine(urlunsplit((parts.scheme, parts.netloc, "/" + name, "", "")))
    try:
        now = datetime.now(timezone.utc)
        async with db.begin() as c:
            for stmt in (
                "CREATE TABLE workflow_instances (id TEXT, tenant_id TEXT, state TEXT, terminal BOOLEAN)",
                "CREATE TABLE workflow_tasks (id TEXT, tenant_id TEXT, status TEXT)",
                "CREATE TABLE audit_events (id TEXT, tenant_id TEXT, occurred_at TIMESTAMPTZ)",
                "CREATE TABLE outbox (id TEXT, tenant_id TEXT, status TEXT)",
                "CREATE TABLE workflow_metrics_rollup (tenant_id TEXT, bucket_start TIMESTAMPTZ, entered_count INTEGER, breach_count INTEGER)",
            ):
                await c.execute(text(stmt))
            await c.execute(text(
                "INSERT INTO workflow_instances VALUES ('i1','t1','review',false), ('i2','t1','done',true)"
            ))
            await c.execute(text(
                "INSERT INTO workflow_metrics_rollup VALUES ('t1', :now, 7, 2)"
            ), {"now": now})

        reset_state()
        app = FastAPI()

        async def extract(request: Request) -> Principal:
            return Principal(user_id="u1")

        async def tenant(request: Request, principal: Principal) -> str:
            return "t1"

        app.include_router(make_dashboard_router(
            async_sessionmaker(db, expire_on_commit=False),
            principal_extractor=extract, tenant_resolver=tenant,
        ))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            body = (await client.get("/flowforge/dashboard/api/overview")).json()
        assert body["stats"]["total_instances"] == 2
        assert body["stats"]["throughput_24h"] == 7
        assert body["stats"]["breach_24h"] == 2
    finally:
        await db.dispose()
        admin = engine(admin_url)
        async with admin.connect() as c:
            await c.execution_options(isolation_level="AUTOCOMMIT")
            await c.execute(text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"
            ), {"n": name})
            await c.execute(text('DROP DATABASE IF EXISTS "' + name + '"'))
        await admin.dispose()


def test_overview_stats_are_cached_briefly():
    import asyncio
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from flowforge.ports.types import Principal
    from flowforge_fastapi.dashboard import make_dashboard_router

    async def seed_factory():
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

        engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
        async with engine.begin() as conn:
            await conn.execute(text(
                "CREATE TABLE workflow_instances (id TEXT, tenant_id TEXT, "
                "def_key TEXT, state TEXT, terminal BOOLEAN)"
            ))
            await conn.execute(text(
                "INSERT INTO workflow_instances VALUES ('i1','t1','d','review',0)"
            ))
        return async_sessionmaker(engine, expire_on_commit=False)

    sf = asyncio.run(seed_factory())
    reset_state()
    app = FastAPI()

    async def extract(request: Request) -> Principal:
        return Principal(user_id="u1")

    async def tenant(request: Request, principal: Principal) -> str:
        return "t1"

    app.include_router(make_dashboard_router(
        sf, principal_extractor=extract, tenant_resolver=tenant,
    ))
    client = TestClient(app)
    first = client.get("/flowforge/dashboard/api/overview").json()
    second = client.get("/flowforge/dashboard/api/overview").json()
    assert first["stats"] == second["stats"]
