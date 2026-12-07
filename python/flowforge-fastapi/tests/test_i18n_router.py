"""U39: i18n catalog endpoint with generated fallback."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.i18n_router import build_i18n_router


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


def _client(sf):
    app = FastAPI()
    app.include_router(build_i18n_router(
        session_factory=sf, local_catalog={"hello": "Generated hello"},
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    return TestClient(app)


def test_external_override_fallback_and_upsert(sf):
    client = _client(sf)
    assert client.get("/i18n/en/hello").json() == {"key": "hello", "value": "Generated hello"}
    assert client.get("/i18n/en/missing").status_code == 404
    assert client.put("/i18n/en/hello", json={
        "lang": "en", "key": "hello", "value": "Host hello",
    }).status_code == 201
    assert client.get("/i18n/en/hello").json()["value"] == "Host hello"
    assert client.put("/i18n/en/hello", json={
        "lang": "fr", "key": "hello", "value": "x",
    }).status_code == 422
