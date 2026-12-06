from fastapi import FastAPI
from fastapi.testclient import TestClient
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state
from flowforge.ports.types import Principal


def test_ops_router_wired():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.get("/ops/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ops_instances_endpoint():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.get("/ops/instances")
    assert r.status_code == 200
    assert "items" in r.json()


def test_ops_stuck_endpoint():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.get("/ops/stuck")
    assert r.status_code == 200
    assert "items" in r.json()


def test_ops_stuck_endpoint():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.get("/ops/stuck?limit=5")
    assert r.status_code == 200
    assert r.json()["threshold_seconds"] == 86400


def test_ops_instances_from_store():
    from dataclasses import dataclass
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    @dataclass
    class Inst:
        id: str
        def_key: str
        state: str

    class Store:
        async def list_instances(self, limit=100):
            return [Inst("i1", "d", "terminal_success")]

    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, instance_store=Store())
    c = TestClient(app)
    r = c.get("/ops/instances")
    assert r.json()["items"][0]["instance_id"] == "i1"
    assert r.json()["items"][0]["terminal"] is True


def test_ops_stuck_from_database():
    import asyncio
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    async def seed():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        old = datetime.now(timezone.utc) - timedelta(days=2)
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE workflow_metrics_rollup (dwell_seconds_sum REAL, dwell_seconds_count INTEGER)"))
            await conn.execute(text("INSERT INTO workflow_metrics_rollup VALUES (3600, 1)"))
            await conn.execute(text("CREATE TABLE workflow_instances (id TEXT, def_key TEXT, state TEXT, terminal INTEGER, updated_at DATETIME)"))
            await conn.execute(text("INSERT INTO workflow_instances VALUES ('i-old','d','review',0,:ts)"), {"ts": old})
        return async_sessionmaker(engine, expire_on_commit=False)

    sf = asyncio.run(seed())
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, session_factory=sf)
    c = TestClient(app)
    r = c.get("/ops/stuck")
    assert r.status_code == 200
    assert r.json()["items"][0]["instance_id"] == "i-old"


def test_ops_instances_store_without_list():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, instance_store=object())
    c = TestClient(app)
    assert c.get("/ops/instances").json() == {"items": []}
