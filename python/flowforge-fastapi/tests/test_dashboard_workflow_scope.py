"""Workflow-scoped overview against a real SQLite database (no mocks)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from flowforge.ports.types import Principal
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from flowforge_fastapi.dashboard import make_dashboard_router

# (tenant, definition, state, terminal). terminal mirrors the engine's state-kind flag.
ROWS = [
    ("t1", "claim", "in_review", 0),
    ("t1", "claim", "in_review", 0),
    ("t1", "claim", "submitted", 0),
    ("t1", "claim", "payment_failed", 1),
    ("t1", "claim", "closed", 1),
    ("t1", "permit", "in_review", 0),
    ("t2", "claim", "in_review", 0),
]


async def _seeded_factory(db_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE workflow_instances (id TEXT PRIMARY KEY, tenant_id TEXT, "
                "def_key TEXT, state TEXT, terminal INTEGER NOT NULL)"
            )
        )
        for index, (tenant, key, state, terminal) in enumerate(ROWS):
            await conn.execute(
                text(
                    "INSERT INTO workflow_instances (id, tenant_id, def_key, state, terminal) "
                    "VALUES (:id, :tenant, :key, :state, :terminal)"
                ),
                {"id": f"i{index}", "tenant": tenant, "key": key, "state": state, "terminal": terminal},
            )
    return async_sessionmaker(engine, class_=AsyncSession)


def _app(session_factory, *, scoped: bool) -> FastAPI:
    app = FastAPI()
    if scoped:

        async def principal_extractor(request: Request) -> Principal:
            return Principal(user_id=request.headers.get("x-user", "u"))

        async def tenant_resolver(request: Request, principal: Principal) -> str:
            return request.headers.get("x-tenant", "")

        router = make_dashboard_router(
            session_factory,
            principal_extractor=principal_extractor,
            tenant_resolver=tenant_resolver,
        )
    else:
        router = make_dashboard_router(session_factory, allow_unscoped=True)
    app.include_router(router)
    return app


async def test_overview_without_workflow_key_has_no_workflow_block(tmp_path):
    factory = await _seeded_factory(tmp_path / "ff.db")
    client = TestClient(_app(factory, scoped=False))
    body = client.get("/flowforge/dashboard/api/overview").json()
    assert "workflow" not in body
    assert "stats" in body


async def test_overview_counts_one_workflow_across_tenants_when_unscoped(tmp_path):
    factory = await _seeded_factory(tmp_path / "ff.db")
    client = TestClient(_app(factory, scoped=False))
    workflow = client.get("/flowforge/dashboard/api/overview?workflow_key=claim").json()["workflow"]
    assert workflow["key"] == "claim"
    # Active is the non-terminal rows: in_review x3 and submitted. payment_failed and
    # closed are terminal, so they are not active.
    assert workflow["active_instances"] == 4
    assert workflow["error_instances"] == 1
    assert workflow["instances_by_state"] == {
        "in_review": 3,
        "submitted": 1,
        "payment_failed": 1,
        "closed": 1,
    }


async def test_overview_is_scoped_to_the_resolved_tenant(tmp_path):
    factory = await _seeded_factory(tmp_path / "ff.db")
    client = TestClient(_app(factory, scoped=True))
    workflow = client.get(
        "/flowforge/dashboard/api/overview?workflow_key=claim",
        headers={"x-tenant": "t2"},
    ).json()["workflow"]
    assert workflow["active_instances"] == 1
    assert workflow["instances_by_state"] == {"in_review": 1}


async def test_tenant_overview_active_count_excludes_terminal_rows(tmp_path):
    factory = await _seeded_factory(tmp_path / "ff.db")
    client = TestClient(_app(factory, scoped=False))
    stats = client.get("/flowforge/dashboard/api/overview").json()["stats"]
    # All seven rows; terminal rows are payment_failed and closed (two claim rows).
    assert stats["total_instances"] == 7
    assert stats["active_instances"] == 5
