import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state
from flowforge.ports.types import Principal


def test_tree_depth_bound():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    assert c.get("/instances/i1/children?depth=1").status_code == 200
    assert c.get("/instances/i1/children?depth=6").status_code == 422


@pytest.mark.asyncio
async def test_tree_rows_sql():
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from flowforge_fastapi.tree_router import _tree_rows
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.execute(__import__("sqlalchemy").text(
            "CREATE TABLE workflow_instance_links (parent_instance_id TEXT, child_instance_id TEXT, state TEXT, status TEXT, tenant_id TEXT)"
        ))
        await conn.execute(__import__("sqlalchemy").text(
            "INSERT INTO workflow_instance_links VALUES ('r','c1','s','running','t1'), ('c1','c2','s','running','t1')"
        ))
    sf = async_sessionmaker(engine, expire_on_commit=False)
    async with sf() as s:
        rows = await _tree_rows(s, "r", "t1", 2)
    assert len(rows) == 2


def test_tree_endpoint_returns_rows():
    import asyncio
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    async def seed():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE workflow_instance_links (parent_instance_id TEXT, child_instance_id TEXT, state TEXT, status TEXT, tenant_id TEXT)"))
            await conn.execute(text("INSERT INTO workflow_instance_links VALUES ('r','c1','s','running','t1')"))
        return async_sessionmaker(engine, expire_on_commit=False)

    sf = asyncio.run(seed())
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, session_factory=sf)
    c = TestClient(app)
    r = c.get("/instances/r/children?depth=1")
    assert r.status_code == 200
    assert r.json()["children"][0]["instance_id"] == "c1"


def test_tree_empty_tenant_401():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    reset_state()
    app = FastAPI()
    async def empty_tenant(request, principal):
        return ""

    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=empty_tenant, allow_inmemory_idempotency=True)
    c = TestClient(app)
    assert c.get("/instances/r/children").status_code == 401


def test_to_tree_nodes():
    from flowforge_fastapi.tree_router import _to_tree_nodes
    out = _to_tree_nodes([{"id": "c1", "level": 1}])
    assert out[0]["instance_id"] == "c1" and out[0]["level"] == 1
