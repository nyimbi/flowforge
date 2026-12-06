"""Intelligence API end-to-end against real SQLite data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.intelligence_router import build_intelligence_router
from flowforge_sqlalchemy import Base

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
RECENT = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for case_id in ("c1", "c2", "c3"):
            await conn.execute(text(
                "INSERT INTO workflow_instances (id, tenant_id, def_key, def_version, "
                "subject_kind, state, terminal, context, created_at) VALUES "
                "(:id, 't1', 'claim', '1', 's', 'done', 1, '{}', :at)"
            ), {"id": case_id, "at": T0})
        rows = [
            ("c1", "start", 1, 0), ("c1", "review", 2, 120),
            ("c2", "start", 1, 0), ("c2", "review", 2, 240),
            ("c3", "start", 1, 0), ("c3", "reject", 2, 180),
        ]
        for case_id, activity, seq, seconds in rows:
            await conn.execute(text(
                "INSERT INTO workflow_events (id, tenant_id, instance_id, seq, event, "
                "occurred_at, payload) VALUES (:id, 't1', :case, :seq, :event, :at, '{}')"
            ), {"id": f"{case_id}-{seq}", "case": case_id, "seq": seq,
                "event": activity, "at": T0 + timedelta(seconds=seconds)})
        await conn.execute(text(
            "INSERT INTO workflow_metrics_rollup (tenant_id, bucket_start, def_key, state, "
            "entered_count, exited_count, dwell_seconds_sum, dwell_seconds_count, "
            "breach_count, failure_count) VALUES "
            "('t1', :at, 'claim', 'review', 3, 2, 120.0, 2, 1, 0)"
        ), {"at": RECENT})
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(sf):
    app = FastAPI()
    app.include_router(build_intelligence_router(
        session_factory=sf,
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    return TestClient(app)


def test_variants_and_dfg(sf):
    client = _client(sf)
    result = client.post("/intelligence/variants", json={"def_key": "claim"}).json()
    assert result["variants"][0] == {"activities": ["start", "review"], "cases": 2}
    assert {"from": "start", "to": "review", "count": 2} in result["directly_follows"]
    empty = client.post("/intelligence/variants", json={"def_key": "other"}).json()
    assert empty == {"variants": [], "directly_follows": []}


def test_time_window_and_conformance(sf):
    client = _client(sf)
    windowed = client.post("/intelligence/variants", json={
        "def_key": "claim", "since": T0.isoformat(),
        "until": (T0 + timedelta(seconds=130)).isoformat(),
    }).json()
    assert windowed["variants"] == [
        {"activities": ["start"], "cases": 2},
        {"activities": ["start", "review"], "cases": 1},
    ]

    gaps = client.post("/intelligence/conformance", json={
        "def_key": "claim", "allowed": [["start", "review"]],
    }).json()
    assert gaps["gaps"] == [{"activities": ["start", "reject"], "cases": 1}]
    clean = client.post("/intelligence/conformance", json={
        "def_key": "claim", "allowed": [["start", "review"], ["start", "reject"]],
    }).json()
    assert clean["gaps"] == []


def test_kpi(sf):
    client = _client(sf)
    result = client.post("/intelligence/kpi", json={
        "name": "entered", "metric": "entered", "group_by": "state",
    }).json()
    assert result == {"name": "entered", "items": [{"bucket": "review", "value": 3.0}]}
    unknown = client.post("/intelligence/kpi", json={
        "name": "bad", "metric": "entered", "group_by": "state", "evil": 1,
    })
    assert unknown.status_code == 422


def test_predict(sf):
    client = _client(sf)
    result = client.post("/intelligence/predict", json={
        "def_key": "claim", "current": ["start"], "default_seconds": 999,
    }).json()
    assert result["remaining_seconds"] == 180.0
    assert result["risk_score"] == 0.0
    fallback = client.post("/intelligence/predict", json={
        "def_key": "claim", "current": ["unknown"], "default_seconds": 42,
        "deviant": ["bad"], "breaches": 1,
    }).json()
    assert fallback["remaining_seconds"] == 42.0
    assert fallback["risk_score"] == 0.1
