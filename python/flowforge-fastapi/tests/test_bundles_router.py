"""U40: signed bundle HTTP import/export."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from flowforge_fastapi.bundles_router import build_bundles_router

DEFINITION = {
    "key": "claim", "version": "1.0.0", "subject_kind": "claim", "initial_state": "draft",
    "states": [{"name": "draft", "kind": "automatic"},
               {"name": "done", "kind": "terminal_success"}],
    "transitions": [{"id": "t1", "from_state": "draft", "to_state": "done", "event": "go"}],
}


def test_import_export_and_errors():
    from flowforge.dsl.bundle import build_bundle

    class Signer:
        def sign(self, payload):
            import hashlib, hmac

            return hmac.new(b"s", payload, hashlib.sha256).hexdigest()

        def verify(self, payload, signature):
            return self.sign(payload) == signature

    app = FastAPI()
    app.include_router(build_bundles_router(secret="s"))
    client = TestClient(app)
    document = build_bundle([DEFINITION], signer=Signer())
    result = client.post("/bundles/import", json={"document": document})
    assert result.status_code == 201 and result.json()["imported"] == ["claim"]
    exported = client.get("/bundles/claim/export")
    assert exported.status_code == 200 and exported.json()["definitions"][0]["key"] == "claim"
    assert client.post("/bundles/import", json={"document": {"bad": 1}}).status_code == 422
    assert client.get("/bundles/missing/export").status_code == 404
