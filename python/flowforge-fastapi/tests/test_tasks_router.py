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
    r = c.post("/tasks/t1/claim", json={"expected_version": 1, "principal_id": "u1"}, headers={"Idempotency-Key": "claim-1"})
    assert r.status_code == 200
    assert r.json()["status"] == "claimed"
    r = c.post("/tasks/t1/complete", json={"principal_id": "u1", "decision": "approve", "values": {}})
    assert r.status_code == 200
    assert r.json()["status"] == "completed"
    r = c.post("/tasks/t1/release")
    assert r.status_code == 200
    assert r.json()["status"] == "open"


def test_tasks_router_full_surface():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    assert c.get("/tasks/t1").status_code == 200
    assert c.post("/tasks/t1/reassign", json={"to_principal_id": "u2"}).status_code == 200
    r = c.post("/tasks/t1/delegate", json={"to_principal_id": "u2", "until": "2026-01-01T00:00:00+00:00"})
    assert r.status_code == 200 and r.json()["delegate"] == "u2"


def test_tasks_router_wired_to_inbox():
    from dataclasses import dataclass
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    @dataclass
    class View:
        id: str
        status: str
        version: int
        assignee_id: str | None = None

    class Inbox:
        def __init__(self):
            self.calls = []

        async def list(self, **kw):
            return [View("t1", "open", 1)], None

        async def claim(self, **kw):
            self.calls.append(("claim", kw))
            return View(kw["task_id"], "claimed", kw["expected_version"] + 1)

        async def complete(self, **kw):
            self.calls.append(("complete", kw))
            return View(kw["task_id"], "completed", 3, kw["principal_id"])

        async def release(self, **kw):
            return View(kw["task_id"], "open", 3)

        async def reassign(self, **kw):
            return View(kw["task_id"], "claimed", 3, kw["to_principal_id"])

        async def delegate(self, **kw):
            self.calls.append(("delegate", kw))

    inbox = Inbox()
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, task_inbox=inbox)
    c = TestClient(app)
    r = c.get("/tasks")
    assert r.json()["items"][0]["id"] == "t1"
    assert c.post("/tasks/t1/claim", json={"expected_version": 1}, headers={"Idempotency-Key": "claim-2"}).json()["status"] == "claimed"
    assert c.post("/tasks/t1/complete", json={"decision": "approve"}).json()["status"] == "completed"
    assert c.post("/tasks/t1/release").json()["status"] == "open"
    assert c.post("/tasks/t1/reassign", json={"to_principal_id": "u2"}).json()["assignee_id"] == "u2"
    assert c.post("/tasks/t1/delegate", json={"to_principal_id": "u2", "until": "2026-01-01T00:00:00+00:00"}).status_code == 200


def test_tasks_router_error_mapping():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal
    from flowforge.ports.task_inbox import TaskConflict, TaskInvalid, TaskNotFound, TaskNotAllowed, FieldError

    class BadInbox:
        async def list(self, **kw):
            raise TaskInvalid(errors=[FieldError("amount", "required", "missing")])
        async def claim(self, **kw):
            raise TaskNotFound("gone")
        async def complete(self, **kw):
            raise TaskInvalid(errors=[FieldError("amount", "required", "missing")])
        async def release(self, **kw):
            raise TaskNotAllowed("nope")
        async def reassign(self, **kw):
            raise TaskConflict("stale")
        async def delegate(self, **kw):
            raise TaskConflict("stale")

    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, task_inbox=BadInbox())
    c = TestClient(app)
    assert c.get("/tasks").status_code == 422
    assert c.post("/tasks/t1/claim", json={"expected_version": 1}, headers={"Idempotency-Key": "claim-3"}).status_code == 404
    r = c.post("/tasks/t1/complete", json={"decision": "approve"})
    assert r.status_code == 422 and r.json()["detail"][0]["field"] == "amount"
    assert c.post("/tasks/t1/release").status_code == 403
    assert c.post("/tasks/t1/reassign", json={"to_principal_id": "u2"}).status_code == 409
    assert c.post("/tasks/t1/delegate", json={"to_principal_id": "u2", "until": "2026-01-01T00:00:00+00:00"}).status_code == 409


def test_tasks_router_unexpected_error():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi import mount_routers, reset_state, StaticPrincipalExtractor, StaticTenantResolver
    from flowforge.ports.types import Principal

    class BrokenInbox:
        async def list(self, **kw):
            raise RuntimeError("boom")

    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True, task_inbox=BrokenInbox())
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/tasks").status_code == 500


def test_claim_requires_idempotency_key():
    reset_state()
    app = FastAPI()
    mount_routers(
        app,
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        tenant_resolver=StaticTenantResolver("t1"),
        allow_inmemory_idempotency=True,
    )
    c = TestClient(app)
    assert c.post("/tasks/t1/claim", json={"expected_version": 1}).status_code == 400


def test_tasks_flag_disabled_returns_404():
    from flowforge_fastapi.tasks_router import build_tasks_router

    class Settings:
        async def get(self, key):
            return False if key == "tasks.enabled" else None

    app = FastAPI()
    app.include_router(build_tasks_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        settings=Settings(),
    ))
    c = TestClient(app)
    assert c.get("/tasks").status_code == 404


def test_tasks_flag_enabled_allows_requests():
    from flowforge_fastapi.tasks_router import build_tasks_router

    class Settings:
        async def get(self, key):
            return True if key == "tasks.enabled" else None

    app = FastAPI()
    app.include_router(build_tasks_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        settings=Settings(),
    ))
    c = TestClient(app)
    assert c.get("/tasks").status_code == 200
