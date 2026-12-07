"""U11: telemetry HTTP endpoint."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.telemetry_router import build_telemetry_router
from flowforge_otel.telemetry import TelemetryCollector


class _Sink:
    def __init__(self):
        self.batches = []

    async def __call__(self, events):
        self.batches.append(list(events))


def _client():
    sink = _Sink()
    collector = TelemetryCollector(sink)
    app = FastAPI()
    app.include_router(build_telemetry_router(
        collector=collector,
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    return TestClient(app), sink, collector


def test_telemetry_endpoint_consent_and_hashing():
    client, sink, collector = _client()
    result = client.post("/telemetry/events", json={"events": [
        {"name": "view", "properties": {"surface": "inbox"}},
        {"name": "view", "properties": {"surface": "inbox"}, "consent": True},
        {"name": "click", "properties": {"result": "ok"}, "consent": True},
    ]})
    assert result.json() == {"accepted": 2, "pending": 2}
    assert len(sink.batches) == 0
    assert client.get("/telemetry/health").json() == {"pending": 2}
    assert collector.pending == 2
    assert client.post("/telemetry/events", json={"events": []}).status_code == 422
