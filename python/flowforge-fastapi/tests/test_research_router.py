"""U16: consented SUS submission and aggregate report."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.research_router import build_research_router, sus_grade, sus_score


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE workflow_research_sus (id TEXT PRIMARY KEY, surface TEXT, "
            "score REAL, grade TEXT, consent BOOLEAN, created_at TIMESTAMPTZ)"
        ))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _client(sf):
    app = FastAPI()
    app.include_router(build_research_router(
        session_factory=sf,
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    return TestClient(app)


def test_sus_scoring_bands():
    assert sus_score([5, 1] * 5) == 100.0
    assert sus_grade(100) == "A" and sus_grade(75) == "B"
    assert sus_grade(70) == "C" and sus_grade(60) == "D"
    assert sus_grade(10) == "F"


def test_submit_and_report(sf):
    client = _client(sf)
    assert client.post("/research/sus", json={
        "answers": [5, 1] * 5, "surface": "inbox", "consent": False,
    }).status_code == 403
    assert client.post("/research/sus", json={
        "answers": [0] * 10, "surface": "inbox", "consent": True,
    }).status_code == 422

    result = client.post("/research/sus", json={
        "answers": [5, 1] * 5, "surface": "inbox", "consent": True,
    })
    assert result.json() == {"score": 100.0, "grade": "A"}

    report = client.get("/research/report").json()
    assert report["items"] == [
        {"surface": "inbox", "responses": 1, "mean_score": 100.0},
    ]
    assert client.get("/research/report?surface=editor").json()["items"] == []
    assert client.get("/research/report?days=0").status_code == 422
