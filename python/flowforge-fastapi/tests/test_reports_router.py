"""U35: reports, saved views and alert threshold evaluation."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.reports_router import _anomaly, _forecast, build_reports_router


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE workflow_metrics_rollup (tenant_id TEXT, bucket_start TIMESTAMPTZ, "
            "state TEXT, entered_count INTEGER, exited_count INTEGER, dwell_seconds_sum REAL, "
            "dwell_seconds_count INTEGER, breach_count INTEGER, failure_count INTEGER)"
        ))
        await conn.execute(text(
            "CREATE TABLE workflow_saved_views (tenant_id TEXT, view_id TEXT, name TEXT, "
            "query_json TEXT, created_by TEXT, updated_at TIMESTAMPTZ, "
            "PRIMARY KEY (tenant_id, view_id))"
        ))
        for index in range(4):
            await conn.execute(text(
                "INSERT INTO workflow_metrics_rollup VALUES "
                "('t1', :at, 'review', 1, 2, 120.0, 2, :breach, 0)"
            ), {
                "at": datetime.now(timezone.utc),
                "breach": index + 1,
            })
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(sf, routing_port=None):
    app = FastAPI()
    app.include_router(build_reports_router(
        session_factory=sf,
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
        routing_port=routing_port,
    ))
    return TestClient(app)


def test_summary_and_forecast(sf):
    client = _client(sf)
    summary = client.get("/reports/summary").json()
    assert summary["buckets"] == 4 and summary["breaches"] == 10
    assert summary["cycle_time_seconds"] == 60.0
    assert summary["forecast"] >= 0
    assert summary["anomaly"] is False
    assert client.get("/reports/summary?days=0").status_code == 422
    assert _forecast([]) == 0.0
    assert _forecast([3.0]) == 3.0
    assert _forecast([1.0, 1.0, 1.0]) == 1.0
    assert _anomaly([1.0, 1.0, 1.0]) is False
    assert _anomaly([1.0, 2.0]) is False
    assert _anomaly([0.0, 0.0, 0.0]) is False
    assert _anomaly([1.0, 1.0, 100.0, 1.0]) is True


def test_saved_views_and_alerts(sf):
    class Router:
        def __init__(self): self.calls = []

        async def route(self, target, body):
            self.calls.append((target, body))

    routing = Router()
    client = _client(sf, routing)
    assert client.post("/reports/views", json={
        "view_id": "v1", "name": "Breaches", "query": {"state": "review"},
    }).status_code == 201
    assert client.get("/reports/views").json()["items"][0]["name"] == "Breaches"
    assert client.post("/reports/views", json={
        "view_id": "v2", "name": "Bad", "query": {"bogus": 1},
    }).status_code == 422

    fired = client.post("/reports/alerts/check", json={
        "metric": "breach_count", "operator": ">", "threshold": 5,
    }).json()
    assert fired["fired"] is True and fired["observed"] == 10
    assert routing.calls[0][0] == "default"
    plain = _client(sf)
    assert plain.post("/reports/alerts/check", json={
        "metric": "breach_count", "operator": ">", "threshold": 5,
    }).json()["fired"] is True
    assert client.post("/reports/alerts/check", json={
        "metric": "x", "operator": "=", "threshold": 1,
    }).status_code == 422
