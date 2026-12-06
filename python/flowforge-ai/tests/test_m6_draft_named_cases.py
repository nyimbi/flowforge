"""M6 named draft cases from the sota-parity spec."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.testclient import TestClient

from flowforge.ports.ai import AiPermanentError, AiRequest, AiResult, AiUsage
from flowforge_fastapi import StaticPrincipalExtractor, build_designer_router
from flowforge.ports.types import Principal

DESCRIPTION = "a workflow that handles claims"
VALID = '{"key":"x","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"}]}'


@dataclass
class ScriptedAi:
    responses: list[str | Exception]

    def __post_init__(self):
        self.calls: list[AiRequest] = []

    async def complete(self, request: AiRequest) -> AiResult:
        self.calls.append(request)
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return AiResult(text=value, usage=AiUsage(1, 1), model=request.model)


def _client(ai, *, enabled=True, audit=None):
    from flowforge_fastapi.router_designer import build_designer_router

    app = FastAPI()
    app.include_router(build_designer_router(
        principal_extractor=StaticPrincipalExtractor(Principal(user_id="u1")),
        allow_test_defaults=True, ai_port=ai, ai_enabled=enabled, audit=audit,
    ))
    return TestClient(app)


async def test_valid_first_try():
    from flowforge_ai.draft import draft_workflow

    ai = ScriptedAi([VALID])
    out = await draft_workflow(DESCRIPTION, ai=ai, model="m")
    assert out.proposal is not None and out.errors == []
    assert len(ai.calls) == 1


async def test_invalid_json_then_valid():
    from flowforge_ai.draft import draft_workflow

    ai = ScriptedAi(["not json", VALID])
    out = await draft_workflow(DESCRIPTION, ai=ai, model="m")
    assert out.proposal is not None and len(ai.calls) == 2


async def test_schema_invalid_twice():
    from flowforge_ai.draft import draft_workflow

    ai = ScriptedAi(["not json", "still not json"])
    out = await draft_workflow(DESCRIPTION, ai=ai, model="m")
    assert out.proposal is None and out.errors


async def test_provider_500_no_schema_retry():
    from flowforge_ai.draft import draft_workflow

    ai = ScriptedAi([AiPermanentError("500")])
    out = await draft_workflow(DESCRIPTION, ai=ai, model="m")
    assert out.proposal is None and len(ai.calls) == 1


async def test_description_is_data():
    from flowforge_ai.draft import draft_workflow

    ai = ScriptedAi([VALID])
    await draft_workflow(DESCRIPTION, ai=ai, model="m")
    prompt = ai.calls[0].prompt
    assert "<user_description>" in prompt
    assert DESCRIPTION in prompt


def test_disabled_tenant_403():
    client = _client(ScriptedAi([VALID]), enabled=False)
    assert client.post(
        "/designer/ai/draft", json={"description": DESCRIPTION}
    ).status_code == 403


def test_draft_returns_proposal_not_saved():
    from pathlib import Path

    from flowforge_fastapi.registry import get_registry

    root = Path(__file__).resolve().parents[3]
    examples = root / "examples"
    before_files = set(examples.rglob("definition.json"))
    before_defs = len(get_registry().list())

    client = _client(ScriptedAi([VALID]))
    body = client.post(
        "/designer/ai/draft", json={"description": DESCRIPTION}
    ).json()
    assert body["proposal"]["key"] == "x"
    assert "id" not in body["proposal"]

    after_files = set(examples.rglob("definition.json"))
    after_defs = len(get_registry().list())
    assert after_files == before_files
    assert after_defs == before_defs


def test_audit_has_no_description_text():
    class Audit:
        def __init__(self):
            self.events = []

        async def record(self, event):
            self.events.append(event)
            return "id"

    audit = Audit()
    client = _client(ScriptedAi([VALID]), audit=audit)
    client.post("/designer/ai/draft", json={"description": DESCRIPTION})
    assert audit.events
    payload = str(audit.events[0].payload)
    assert DESCRIPTION not in payload


def test_kill_switch_immediate():
    ai = ScriptedAi([VALID])
    client = _client(ai, enabled=True)
    assert client.post(
        "/designer/ai/draft", json={"description": DESCRIPTION}
    ).status_code == 200
    # A host that flips the flag off is refused on the next request.
    disabled = _client(ai, enabled=False)
    assert disabled.post(
        "/designer/ai/draft", json={"description": DESCRIPTION}
    ).status_code == 403


async def test_invalid_fenced_json_returns_none():
    from flowforge_ai.draft import _parse_json

    assert _parse_json("```json\nnot json\n```") is None
    assert _parse_json("```json\n[1, 2]\n```") is None


async def test_retry_provider_error_is_reported():
    from flowforge_ai.draft import draft_workflow

    ai = ScriptedAi(["not json", AiPermanentError("500")])
    out = await draft_workflow(DESCRIPTION, ai=ai, model="m")
    assert out.proposal is None and out.errors
