"""U5-7: role bundles and API enforcement."""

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
from flowforge_fastapi.ops_actions import OpsActions, OpsContext
from flowforge_fastapi.registry import IdempotencyStore
from flowforge_fastapi.roles import ROLE_PERMISSIONS, permissions_for, register_roles
from flowforge_sqlalchemy import Base


class CatalogRbac:
    def __init__(self, allow_ops=True):
        self.allow_ops = allow_ops
        self.registered: list[str] = []

    async def register_permission(self, name, description, deprecated_aliases=None):
        if name not in self.registered:
            self.registered.append(name)

    async def has_permission(self, principal, permission, scope):
        if permission == "workflow.ops.act":
            return self.allow_ops
        return True


async def _async_true():
    return True


async def _client(sf, rbac):
    reset_state()
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="exec")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        session_factory=sf,
        rbac_resolver=rbac,
        ops_settings=type("S", (), {
            "get": lambda self, key: _async_true(),
        })(),
        ops_actions=OpsActions(OpsContext(
            session_factory=sf, rbac=rbac, tenant_id="t1",
        )),
    )
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def test_startup_registers_role_catalogue():
    from fastapi.testclient import TestClient

    rbac = CatalogRbac()
    app = FastAPI()
    from flowforge_fastapi import mount_routers
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
        rbac_resolver=rbac,
    )
    with TestClient(app) as client:
        assert client.get("/ops/roles").status_code == 200
    assert "workflow.ops.act" in rbac.registered


async def test_register_roles_is_idempotent():
    rbac = CatalogRbac()
    first = await register_roles(rbac)
    second = await register_roles(rbac)
    assert first == second
    assert len(first) == len(set(first))
    assert "workflow.ops.act" in first
    assert permissions_for("executive") == ("workflow.overview.read",)
    assert permissions_for("unknown") == ()


async def test_executive_cannot_force_transition():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        now = datetime.now(timezone.utc)
        await conn.execute(text(
            "INSERT INTO workflow_instances "
            "(id, tenant_id, def_key, def_version, subject_kind, state, terminal, context, created_at, updated_at) "
            "VALUES ('i1','t1','d','1','s','review',false,'{}',:now,:now)"
        ), {"now": now})
    sf = async_sessionmaker(engine, expire_on_commit=False)
    rbac = CatalogRbac(allow_ops=False)
    try:
        async with await _client(sf, rbac) as client:
            response = await client.post(
                "/ops/instances/i1/force-transition",
                json={"to_state": "done", "reason": "operator decision recorded"},
                headers={"Idempotency-Key": "exec-denied"},
            )
            roles = (await client.get("/ops/roles")).json()
        assert response.status_code == 403
        assert "executive" in roles["roles"]
        assert ROLE_PERMISSIONS["operator"] == (
            "workflow.overview.read", "workflow.ops.act", "workflow.task.read",
        )
    finally:
        await engine.dispose()
