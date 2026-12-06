"""Deployment router: real SQLite store, FastAPI TestClient, no mocks."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.deployments_router import build_deployments_router
from flowforge_sqlalchemy import Base
from flowforge_sqlalchemy.deployments import SqlAlchemyDeploymentStore


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(sf):
    store = SqlAlchemyDeploymentStore(sf)
    app = FastAPI()
    app.include_router(build_deployments_router(
        store=store,
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    return TestClient(app), store


def _create(client, *, def_key="claim", strategy="canary"):
    return client.post("/deployments", json={
        "def_key": def_key, "blue_version": "1.0.0", "green_version": "2.0.0",
        "strategy": strategy, "requested_by": "ops@example.test",
    })


def test_create_list_get_and_404(sf):
    client, _ = _client(sf)
    created = _create(client)
    assert created.status_code == 201
    record_id = created.json()["id"]
    assert created.json()["status"] == "prepared"
    assert client.get("/deployments").json()["items"][0]["id"] == record_id
    assert client.get("/deployments?def_key=claim").json()["items"][0]["id"] == record_id
    assert client.get("/deployments?def_key=other").json()["items"] == []
    assert client.get(f"/deployments/{record_id}").json()["id"] == record_id
    assert client.get("/deployments/missing").status_code == 404


def test_resolve_idle_and_active(sf):
    client, store = _client(sf)
    response = client.get("/deployments/resolve", params={
        "def_key": "claim", "subject": "s1", "fallback": "1.0.0",
    })
    assert response.json()["version"] == "1.0.0"

    record_id = _create(client).json()["id"]
    record = asyncio.run(store.get(record_id, tenant_id="t1"))
    record.status = "running"
    record.canary_percentage = 100
    asyncio.run(store.save(record))
    response = client.get("/deployments/resolve", params={
        "def_key": "claim", "subject": "s1", "fallback": "1.0.0",
    })
    assert response.json() == {"def_key": "claim", "version": "2.0.0"}


def test_start_pause_resume_rollback(sf):
    client, store = _client(sf)

    # From prepared: only start and rollback are legal.
    early_id = _create(client, def_key="early").json()["id"]
    assert client.post(f"/deployments/{early_id}/pause").status_code == 409
    assert client.post(f"/deployments/{early_id}/resume").status_code == 409
    assert client.post(f"/deployments/{early_id}/rollback").status_code == 200
    assert client.post(f"/deployments/{early_id}/rollback").status_code == 409

    record_id = _create(client).json()["id"]
    assert client.post(f"/deployments/{record_id}/pause").status_code == 409
    assert client.post(f"/deployments/{record_id}/start").json()["status"] == "running"
    assert client.post(f"/deployments/{record_id}/start").status_code == 409
    assert client.post(f"/deployments/{record_id}/pause").json()["status"] == "paused"
    assert client.post(f"/deployments/{record_id}/pause").status_code == 409
    assert client.post(f"/deployments/{record_id}/resume").json()["status"] == "running"
    assert client.post(f"/deployments/{record_id}/resume").status_code == 409
    rolled = client.post(f"/deployments/{record_id}/rollback").json()
    assert rolled["status"] == "rolled_back" and rolled["rolled_back_at"] is not None
    assert client.post(f"/deployments/{record_id}/rollback").status_code == 409

    record = asyncio.run(store.get(record_id, tenant_id="t1"))
    assert record.canary_percentage == 0


def test_pipeline_stages_and_gates(sf):
    client, store = _client(sf)
    record_id = _create(client).json()["id"]
    assert client.post(f"/deployments/{record_id}/stage", json={"evidence": {}}).status_code == 409
    client.post(f"/deployments/{record_id}/start")

    # Stage 1 needs two named evidence keys.
    response = client.post(f"/deployments/{record_id}/stage", json={
        "evidence": {"schema_valid": True},
    })
    assert response.status_code == 422 and "semver_valid" in response.json()["detail"]

    evidence = {
        "validate": {"schema_valid": True, "semver_valid": True},
        "build": {"checksum_recorded": True},
        "shadow": {"shadow_smoke_passed": True},
        "canary": {"error_budget_ok": True},
        "promote": {"signoff_recorded": True},
    }
    expected_next = ["build", "shadow", "canary", "promote", "done"]
    for (stage, proof), next_stage in zip(evidence.items(), expected_next):
        response = client.post(f"/deployments/{record_id}/stage", json={"evidence": proof})
        assert response.status_code == 200, response.text
        assert response.json()["stage"] == next_stage

    record = asyncio.run(store.get(record_id, tenant_id="t1"))
    assert record.status == "completed"
    assert record.completed_at is not None
    assert record.canary_percentage == 100
    assert client.post(f"/deployments/{record_id}/stage", json={"evidence": {}}).status_code == 409


def test_request_rejects_unknown_fields(sf):
    client, _ = _client(sf)
    response = _create(client, strategy="bogus")
    assert response.status_code == 422
