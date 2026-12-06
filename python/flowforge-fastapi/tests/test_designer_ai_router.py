from fastapi import FastAPI
from fastapi.testclient import TestClient
from flowforge_fastapi import mount_routers, StaticPrincipalExtractor, StaticTenantResolver, reset_state
from flowforge.ports.types import Principal


def test_ai_draft_disabled_403():
    reset_state()
    app = FastAPI()
    mount_routers(app, principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")), tenant_resolver=StaticTenantResolver("t1"), allow_inmemory_idempotency=True)
    c = TestClient(app)
    r = c.post("/designer/ai/draft", json={"description": "a workflow that handles claims"})
    assert r.status_code == 403


def test_ai_draft_returns_proposal(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi.router_designer import build_designer_router
    from flowforge.ports.ai import AiRequest, AiResult, AiUsage

    class FakeAi:
        async def complete(self, request: AiRequest):
            return AiResult(text='{"key":"x","states":[]}', usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)

    app = FastAPI()
    app.include_router(build_designer_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        allow_test_defaults=True, ai_port=FakeAi(), ai_enabled=True,
    ))
    c = TestClient(app)
    r = c.post("/designer/ai/draft", json={"description": "a workflow that handles claims"})
    assert r.status_code == 200
    assert r.json()["proposal"]["key"] == "x"


def test_ai_draft_rbac_denied():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi.router_designer import build_designer_router

    class DenyRbac:
        async def has_permission(self, principal, permission, scope):
            return False

    app = FastAPI()
    app.include_router(build_designer_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        allow_test_defaults=True, ai_port=object(), ai_enabled=True, rbac=DenyRbac(),
    ))
    c = TestClient(app)
    assert c.post("/designer/ai/draft", json={"description": "a workflow that handles claims"}).status_code == 403


def test_ai_draft_bad_description():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi.router_designer import build_designer_router

    app = FastAPI()
    app.include_router(build_designer_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        allow_test_defaults=True, ai_port=object(), ai_enabled=True,
    ))
    c = TestClient(app)
    assert c.post("/designer/ai/draft", json={"description": "short"}).status_code == 422


def test_ai_draft_rbac_allowed():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from flowforge_fastapi.router_designer import build_designer_router
    from flowforge.ports.ai import AiRequest, AiResult, AiUsage

    class FakeAi:
        async def complete(self, request: AiRequest):
            return AiResult(text="not json", usage=AiUsage(input_tokens=0, output_tokens=0), model=request.model)

    class AllowRbac:
        async def has_permission(self, principal, permission, scope):
            return True

    app = FastAPI()
    app.include_router(build_designer_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        allow_test_defaults=True, ai_port=FakeAi(), ai_enabled=True, rbac=AllowRbac(),
    ))
    c = TestClient(app)
    assert c.post("/designer/ai/draft", json={"description": "a workflow that handles claims"}).status_code == 200
