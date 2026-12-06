"""U5-6: bulk operator actions with a dry-run plan token."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge.ports.types import Principal
from flowforge_fastapi import (
    StaticPrincipalExtractor,
    StaticTenantResolver,
    mount_routers,
    reset_state,
)
from flowforge_fastapi.ops_actions import OpsActions, OpsContext, plan_token
from flowforge_fastapi.registry import IdempotencyStore
from flowforge_sqlalchemy import Base


class Settings:
    async def get(self, key):
        return True if key == "ops.enabled" else None


class Rbac:
    async def has_permission(self, principal, permission, scope):
        return True


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    async with factory() as session:
        for iid, terminal in (("i1", False), ("i2", False), ("i3", True)):
            await session.execute(text(
                "INSERT INTO workflow_instances "
                "(id, tenant_id, def_key, def_version, subject_kind, state, terminal, context, created_at, updated_at) "
                "VALUES (:id, 't1', 'd', '1', 's', 'review', :terminal, '{}', :now, :now)"
            ), {"id": iid, "terminal": int(terminal), "now": now})
        await session.commit()
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def client(sf):
    reset_state()
    app = FastAPI()
    ctx = OpsContext(session_factory=sf, settings=Settings(), rbac=Rbac(), tenant_id="t1")
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=sf,
        ops_settings=Settings(),
        rbac_resolver=Rbac(),
        ops_actions=OpsActions(ctx),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_bulk_dry_run_plan_token(client):
    response = await client.post(
        "/ops/bulk/force-transition",
        json={"instance_ids": ["i1", "i2"], "dry_run": True},
        headers={"Idempotency-Key": "plan-1"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["instance_id"] for item in body["plan"]] == ["i1", "i2"]
    assert body["plan_token"] == plan_token(["i1", "i2"], "force-transition")
    # Order does not change the token.
    assert plan_token(["i2", "i1"], "force-transition") == body["plan_token"]


async def test_bulk_partial_failure(client):
    plan = (await client.post(
        "/ops/bulk/force-transition",
        json={"instance_ids": ["i1", "i2", "i3"], "dry_run": True},
        headers={"Idempotency-Key": "plan-2"},
    )).json()
    response = await client.post(
        "/ops/bulk/force-transition",
        json={
            "instance_ids": ["i1", "i2", "i3"],
            "plan_token": plan["plan_token"],
            "to_state": "done",
            "reason": "operator bulk decision",
        },
        headers={"Idempotency-Key": "apply-2"},
    )
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert [r["instance_id"] for r in results] == ["i1", "i2", "i3"]
    statuses = {r["instance_id"]: r["status"] for r in results}
    assert statuses == {"i1": "ok", "i2": "ok", "i3": "error"}
    assert "terminal" in statuses_body(results)


def statuses_body(results):
    return " ".join(str(r["detail"]) for r in results)


def test_as_dict_handles_non_mapping():
    from flowforge_fastapi.ops_actions import _as_dict

    assert _as_dict(None) == {}


async def test_bulk_rejects_bad_plan_and_bounds(client):
    mismatch = await client.post(
        "/ops/bulk/force-transition",
        json={"instance_ids": ["i1"], "plan_token": "wrong"},
        headers={"Idempotency-Key": "apply-bad"},
    )
    assert mismatch.status_code == 409
    too_many = await client.post(
        "/ops/bulk/force-transition",
        json={"instance_ids": [f"i{n}" for n in range(501)], "dry_run": True},
        headers={"Idempotency-Key": "too-many"},
    )
    assert too_many.status_code == 422
    empty = await client.post(
        "/ops/bulk/force-transition",
        json={"instance_ids": [], "dry_run": True},
        headers={"Idempotency-Key": "empty"},
    )
    assert empty.status_code == 422
