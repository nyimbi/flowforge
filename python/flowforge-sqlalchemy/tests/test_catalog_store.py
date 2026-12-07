"""U39: host-editable i18n catalog store."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_sqlalchemy.catalog_store import SqlAlchemyCatalog


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE i18n_catalog (tenant_id TEXT, lang TEXT, key TEXT, "
            "value TEXT, updated_at TIMESTAMPTZ, PRIMARY KEY (tenant_id, lang, key))"
        ))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def test_catalog_get_upsert_and_validation(sf):
    store = SqlAlchemyCatalog(sf)
    assert asyncio.run(store.get("t1", "en", "missing")) is None
    asyncio.run(store.upsert("t1", "en", "hello", "Hello"))
    assert asyncio.run(store.get("t1", "en", "hello")) == "Hello"
    assert asyncio.run(store.get("t2", "en", "hello")) is None
    asyncio.run(store.upsert("t1", "fr-CA", "hello", "Bonjour"))
    assert asyncio.run(store.get("t1", "fr-CA", "hello")) == "Bonjour"
    with pytest.raises(ValueError, match="invalid language"):
        asyncio.run(store.get("t1", "EN_us", "hello"))
    with pytest.raises(ValueError, match="key and value"):
        asyncio.run(store.upsert("t1", "en", "", "value"))
