"""U10: connector enablement store against real SQLite."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.connector_enablement import SqlAlchemyConnectorEnablement


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def test_connector_enablement_store(sf):
    store = SqlAlchemyConnectorEnablement(sf)
    assert asyncio.run(store.disable(tenant_id="t1", connector_id="http")) is False
    row = asyncio.run(store.enable(
        tenant_id="t1", connector_id="http", credentials_ref="secret-ref",
    ))
    assert row.enabled is True and row.credentials_ref == "secret-ref"
    fetched = asyncio.run(store.get(tenant_id="t1", connector_id="http"))
    assert fetched is not None and fetched.enabled is True
    assert asyncio.run(store.get(tenant_id="t2", connector_id="http")) is None

    same = asyncio.run(store.enable(tenant_id="t1", connector_id="http"))
    assert same.enabled is True and same.credentials_ref is None

    healthy = asyncio.run(store.set_health(
        tenant_id="t1", connector_id="http", status="ok",
    ))
    assert healthy is not None and healthy.health == "ok"
    assert asyncio.run(store.set_health(
        tenant_id="t1", connector_id="missing", status="failed",
    )) is None
    with pytest.raises(ValueError, match="invalid health status"):
        asyncio.run(store.set_health(tenant_id="t1", connector_id="http", status="bad"))

    assert asyncio.run(store.disable(tenant_id="t1", connector_id="http")) is True
    assert asyncio.run(store.get(tenant_id="t1", connector_id="http")).enabled is False
    assert len(asyncio.run(store.list_for_tenant(tenant_id="t1"))) == 1
    assert asyncio.run(store.list_for_tenant(tenant_id="t2")) == []
