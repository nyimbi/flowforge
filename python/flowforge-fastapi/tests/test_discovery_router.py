"""U37: discovery endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from flowforge_fastapi.discovery_router import build_discovery_router

BUNDLES = [{"project": {"domain": "insurance"}, "jtbds": [{
    "id": "claim", "title": "File a claim", "actor": {"role": "claimant"},
    "compliance": ["HIPAA"], "data_sensitivity": ["PHI"],
    "situation": "covered loss", "motivation": "recover", "outcome": "triage",
}]}]


def test_discovery_endpoint():
    app = FastAPI()
    app.include_router(build_discovery_router())
    client = TestClient(app)
    result = client.post("/discovery/jtbds", json={
        "query": "HIPAA claim", "bundles": BUNDLES,
        "filters": {"compliance": ["HIPAA"]},
    }).json()
    assert result["items"][0]["id"] == "claim"
    assert result["items"][0]["score"] > 0
    empty = client.post("/discovery/jtbds", json={
        "query": "HIPAA", "bundles": BUNDLES,
        "filters": {"compliance": ["SOX"]},
    }).json()
    assert empty == {"items": []}
