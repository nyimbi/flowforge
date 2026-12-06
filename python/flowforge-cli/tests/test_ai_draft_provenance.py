from __future__ import annotations

from datetime import datetime, timezone

from flowforge_cli.ai_provenance import build_provenance, with_provenance


def test_provenance_recorded():
    p = build_provenance(model="m", prompt_sha256="abc", generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert set(p) == {"model", "prompt_sha256", "generated_at"}
    spec = with_provenance({"key": "x"}, p)
    assert spec["provenance"]["model"] == "m"


def test_regen_identical_with_provenance():
    import json
    p = build_provenance(model="m", prompt_sha256="abc", generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    a = json.dumps(with_provenance({"key": "x"}, p), sort_keys=True)
    b = json.dumps(with_provenance({"key": "x"}, p), sort_keys=True)
    assert a == b


def test_build_ai_port_from_env(monkeypatch):
    from flowforge_cli.commands.jtbd_ai_draft import build_ai_port_from_env, write_spec_with_provenance
    monkeypatch.setenv("FLOWFORGE_AI_PROVIDER", "anthropic")
    port = build_ai_port_from_env()
    assert hasattr(port, "complete")
    monkeypatch.setenv("FLOWFORGE_AI_PROVIDER", "openai_compatible")
    assert hasattr(build_ai_port_from_env(), "complete")
    spec = write_spec_with_provenance({"key": "x"}, model="m", prompt_sha256="abc")
    assert spec["provenance"]["model"] == "m"


def test_generate_draft_via_ai_port(monkeypatch):
    from flowforge_cli.commands.jtbd_ai_draft import generate_draft_via_ai_port

    class FakeAi:
        async def complete(self, request):
            from flowforge.ports.ai import AiResult, AiUsage
            return AiResult(text='{"id":"draft","name":"Draft"}', usage=AiUsage(input_tokens=1, output_tokens=1), model=request.model)

    import flowforge_cli.commands.jtbd_ai_draft as mod
    monkeypatch.setattr(mod, "build_ai_port_from_env", lambda: FakeAi())
    monkeypatch.setenv("FLOWFORGE_AI_PROVIDER", "anthropic")
    spec, prov = generate_draft_via_ai_port("a claim workflow")
    assert spec["id"] == "draft"
    assert set(prov) == {"model", "prompt_sha256", "generated_at"}
