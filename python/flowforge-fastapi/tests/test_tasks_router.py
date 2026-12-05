from fastapi import FastAPI
from fastapi.testclient import TestClient
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state
from flowforge.ports.types import Principal


def test_tasks_router_wired():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.get("/tasks")
    assert r.status_code == 200
    assert "items" in r.json()


def test_tasks_claim_release_complete_endpoints():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.post("/tasks/t1/claim", json={"expected_version": 1, "principal_id": "u1"})
    assert r.status_code == 200
    assert r.json()["status"] == "claimed"
    r = c.post("/tasks/t1/complete", json={"principal_id": "u1", "decision": "approve", "values": {}})
    assert r.status_code == 200
    assert r.json()["status"] == "completed"
    r = c.post("/tasks/t1/release")
    assert r.status_code == 200
    assert r.json()["status"] == "open"
