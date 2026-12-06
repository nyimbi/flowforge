from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from flowforge_cli.ai_provenance import build_provenance, with_provenance


def _valid_spec(**overrides):
    """Known-good canonical JtbdSpec payload for the fake AiPort."""
    spec = {
        "id": "claim_intake",
        "version": "1.0.0",
        "title": "Intake a new claim",
        "actor": {"role": "intake_clerk"},
        "situation": "A claimant submits a new claim through the portal with incident details.",
        "motivation": "Capture the incident details and route the claim for triage before the SLA expires.",
        "outcome": "A claim record exists with status=intake and a triage task is queued.",
        "success_criteria": [
            "claim_id is generated and stored within 5 seconds of submission",
            "intake form data is persisted with all required fields validated",
            "a triage task is queued in the assignment service within 30 seconds",
        ],
    }
    spec.update(overrides)
    return spec


class FakeAi:
    """AiPort fake returning a valid JtbdSpec and recording the real request."""

    def __init__(self, spec=None):
        self.spec = spec or _valid_spec()
        self.requests = []

    async def complete(self, request):
        from flowforge.ports.ai import AiResult, AiUsage

        self.requests.append(request)
        return AiResult(
            text=json.dumps(self.spec),
            usage=AiUsage(input_tokens=10, output_tokens=20),
            model=request.model,
        )


def _wire(monkeypatch, mod, ai):
    monkeypatch.setattr(mod, "build_ai_port_from_env", lambda: ai)
    monkeypatch.setenv("FLOWFORGE_AI_PROVIDER", "anthropic")


def test_provenance_recorded():
    p = build_provenance(model="m", prompt_sha256="abc", generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert set(p) == {"model", "prompt_sha256", "generated_at"}
    spec = with_provenance({"key": "x"}, p)
    assert spec["provenance"]["model"] == "m"


def test_regen_identical_with_provenance():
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


def test_generate_draft_via_ai_port_real_generator(monkeypatch):
    """AiPort path runs the real NlToJtbdGenerator and yields a valid JtbdSpec."""
    from flowforge_cli.commands.jtbd_ai_draft import generate_draft_via_ai_port
    from flowforge_jtbd.dsl import JtbdSpec

    import flowforge_cli.commands.jtbd_ai_draft as mod
    ai = FakeAi()
    _wire(monkeypatch, mod, ai)
    draft = generate_draft_via_ai_port("a clerk takes a new claim through the portal")

    validated = JtbdSpec.model_validate(draft.spec)
    assert validated.id == "claim_intake"
    assert validated.actor.role == "intake_clerk"
    assert len(validated.success_criteria) == 3
    assert set(draft.provenance) == {"model", "prompt_sha256", "generated_at"}
    # Provenance is bound to the *actual* prompt the real generator sent.
    assert draft.provenance["prompt_sha256"] == hashlib.sha256(
        ai.requests[0].prompt.encode("utf-8")
    ).hexdigest()
    assert "JtbdSpec schema" in ai.requests[0].prompt
    assert ai.requests[0].system  # real generator system prompt forwarded
    assert draft.hints == {"compliance": (), "sensitivity": (), "retried": False}


def test_generate_draft_via_ai_port_no_proposal(monkeypatch):
    """Persistent parser failure surfaces as an error, never a fake spec."""
    import pytest
    from flowforge_jtbd.ai.nl_to_jtbd import NlToJtbdError

    import flowforge_cli.commands.jtbd_ai_draft as mod
    _wire(monkeypatch, mod, FakeAi(spec={"bad": "payload"}))
    with pytest.raises(NlToJtbdError):
        mod.generate_draft_via_ai_port("a claim workflow")


def test_generate_draft_via_ai_port_none_model(monkeypatch):
    import flowforge_cli.commands.jtbd_ai_draft as mod
    ai = FakeAi()
    _wire(monkeypatch, mod, ai)
    monkeypatch.delenv("FLOWFORGE_AI_MODEL", raising=False)
    draft = mod.generate_draft_via_ai_port("a claim workflow", model=None)
    assert draft.provenance["model"] == "claude-sonnet-5-5"
    assert ai.requests[0].model == "claude-sonnet-5-5"


def test_generate_draft_via_ai_port_with_bundle_context(monkeypatch):
    import flowforge_cli.commands.jtbd_ai_draft as mod
    ai = FakeAi()
    _wire(monkeypatch, mod, ai)
    ctx = {"project": {"domain": "claims"}, "shared": {"roles": ["intake_clerk"]}}
    mod.generate_draft_via_ai_port("a claim workflow", bundle_context=ctx)
    assert "claims" in ai.requests[0].prompt


def test_command_writes_spec_with_provenance(tmp_path, monkeypatch):
    """CLI writes a real, lint-clean JtbdSpec carrying provenance."""
    from typer.testing import CliRunner
    from flowforge_cli.main import app
    from flowforge_jtbd.dsl import JtbdSpec

    import flowforge_cli.commands.jtbd_ai_draft as mod
    ai = FakeAi()
    _wire(monkeypatch, mod, ai)
    out = tmp_path / "draft.json"
    result = CliRunner().invoke(
        app, ["jtbd", "ai-draft", "a claim workflow", "--out", str(out)]
    )
    assert result.exit_code == 0, result.output
    written = json.loads(out.read_text())
    assert set(written["provenance"]) == {"model", "prompt_sha256", "generated_at"}
    validated = JtbdSpec.model_validate(
        {k: v for k, v in written.items() if k != "provenance"}
    )
    assert validated.id == "claim_intake"
    assert written["provenance"]["prompt_sha256"] == hashlib.sha256(
        ai.requests[0].prompt.encode("utf-8")
    ).hexdigest()


def test_command_prints_spec_without_out(monkeypatch):
    from typer.testing import CliRunner
    from flowforge_cli.main import app

    import flowforge_cli.commands.jtbd_ai_draft as mod
    _wire(monkeypatch, mod, FakeAi())
    result = CliRunner().invoke(app, ["jtbd", "ai-draft", "a claim workflow"])
    assert result.exit_code == 0 and '"provenance"' in result.output
    assert '"success_criteria"' in result.output


def test_command_declared_role_in_context(tmp_path, monkeypatch):
    """--domain and --bundle-context flow into the real generator prompt."""
    from typer.testing import CliRunner
    from flowforge_cli.main import app

    import flowforge_cli.commands.jtbd_ai_draft as mod
    ai = FakeAi()
    _wire(monkeypatch, mod, ai)
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps({"project": {}, "shared": {"roles": []}}))
    out = tmp_path / "draft.json"
    result = CliRunner().invoke(
        app,
        [
            "jtbd", "ai-draft", "a claim workflow", "--domain", "claims",
            "--bundle-context", str(bundle), "--out", str(out),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "claims" in ai.requests[0].prompt


def test_command_ai_port_failure_exits_one(monkeypatch):
    from typer.testing import CliRunner
    from flowforge_cli.main import app

    import flowforge_cli.commands.jtbd_ai_draft as mod

    def _boom(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(mod, "generate_draft_via_ai_port", _boom)
    monkeypatch.setenv("FLOWFORGE_AI_PROVIDER", "anthropic")
    result = CliRunner().invoke(app, ["jtbd", "ai-draft", "a claim workflow"])
    assert result.exit_code == 1
    assert "generation failed: provider down" in result.output


def test_command_actor_role_already_declared(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from flowforge_cli.main import app

    import flowforge_cli.commands.jtbd_ai_draft as mod
    ai = FakeAi()
    _wire(monkeypatch, mod, ai)
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps({
        "project": {}, "shared": {"roles": ["intake_clerk"]},
    }))
    out = tmp_path / "draft.json"
    result = CliRunner().invoke(
        app,
        ["jtbd", "ai-draft", "a claim workflow", "--bundle-context", str(bundle), "--out", str(out)],
    )
    assert result.exit_code == 0, result.output
    assert "actor_role_undeclared" not in result.output


def test_command_without_actor_role(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from flowforge_cli.main import app

    import flowforge_cli.commands.jtbd_ai_draft as mod

    bare = _valid_spec()
    bare.pop("actor")

    def _draft(*args, **kwargs):
        return mod.AiDraftResult(
            spec=bare,
            provenance={"model": "m", "prompt_sha256": "h", "generated_at": "now"},
            hints={"compliance": (), "sensitivity": (), "retried": False},
        )

    monkeypatch.setattr(mod, "generate_draft_via_ai_port", _draft)
    monkeypatch.setenv("FLOWFORGE_AI_PROVIDER", "anthropic")
    out = tmp_path / "draft.json"
    result = CliRunner().invoke(app, ["jtbd", "ai-draft", "a claim workflow", "--out", str(out)])
    assert result.exit_code == 0, result.output
