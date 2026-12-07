"""U10: connector catalog and tenant enablement HTTP surface."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.connectors_router import build_connectors_router
from flowforge_connectors.registry import ConnectorRegistry, ManifestError
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.connector_enablement import SqlAlchemyConnectorEnablement


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _ok_health(**kwargs):
    return "ok"


async def _bad_health(**kwargs):
    return "bogus"


def _client(sf, *, health_check=None):
    app = FastAPI()
    app.include_router(build_connectors_router(
        registry=ConnectorRegistry(),
        store=SqlAlchemyConnectorEnablement(sf),
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
        health_check=health_check,
    ))
    return TestClient(app)


def test_catalog_and_enablement(sf):
    client = _client(sf)
    listed = client.get("/connectors").json()["items"]
    assert len(listed) == 8
    assert all(item["enabled"] is False for item in listed)
    assert client.get("/connectors/http").json()["name"] == "HTTP"
    assert client.get("/connectors/missing").status_code == 404

    created = client.post("/connectors/sqs/enable", json={"credentials_ref": "secret-ref"})
    assert created.status_code == 201 and created.json()["enabled"] is True
    assert client.get("/connectors/sqs").json()["enabled"] is True
    assert client.post("/connectors/sqs/disable").json()["enabled"] is False
    assert client.get("/connectors?category=event_bus").json()["items"][0]["id"] == "kafka"


def test_credentials_and_health(sf):
    client = _client(sf, health_check=_ok_health)
    assert client.post("/connectors/kafka/enable", json={}).status_code == 422
    assert client.post("/connectors/kafka/enable", json={"credentials_ref": "secret-ref"}).status_code == 201
    assert client.get("/connectors/kafka/health").json() == {"status": "ok"}

    plain = _client(sf)
    assert plain.get("/connectors/http/health").json() == {"status": "unconfigured"}
    bad = _client(sf, health_check=_bad_health)
    assert bad.get("/connectors/s3/health").status_code == 422


def test_store_branches(sf):
    import asyncio

    store = SqlAlchemyConnectorEnablement(sf)
    assert asyncio.run(store.disable(tenant_id="t1", connector_id="http")) is False
    asyncio.run(store.enable(tenant_id="t1", connector_id="http", credentials_ref="r"))
    assert asyncio.run(store.set_health(tenant_id="t1", connector_id="missing", status="ok")) is None
    with pytest.raises(ValueError, match="invalid health status"):
        asyncio.run(store.set_health(tenant_id="t1", connector_id="http", status="bad"))
    assert len(asyncio.run(store.list_for_tenant(tenant_id="t1"))) == 1
