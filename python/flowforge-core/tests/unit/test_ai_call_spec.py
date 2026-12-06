"""U7-1: ai_call DSL validation and its canonical messages."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl.workflow_def import AiCallSpec, Effect


def _valid(**overrides):
    base = {
        "prompt_template": "Summarise {{claim_id}}",
        "inputs": {"claim_id": "context.id"},
        "output_schema": {"type": "object", "properties": {"score": {"type": "number"}}},
    }
    base.update(overrides)
    return base


def test_defaults_and_field_bounds():
    spec = AiCallSpec.model_validate(_valid())
    assert spec.model is None
    assert spec.max_tokens == 1024
    assert spec.max_cost_usd == 0.5
    assert spec.timeout_seconds == 60
    assert spec.retries == 2
    assert spec.review is False
    with pytest.raises(ValidationError):
        AiCallSpec.model_validate(_valid(max_tokens=0))
    with pytest.raises(ValidationError):
        AiCallSpec.model_validate(_valid(max_cost_usd=0))
    with pytest.raises(ValidationError):
        AiCallSpec.model_validate(_valid(timeout_seconds=0))
    with pytest.raises(ValidationError):
        AiCallSpec.model_validate(_valid(retries=4))


def test_placeholder_without_input_message():
    with pytest.raises(ValidationError, match=r"placeholder \{\{x\}\} has no input"):
        AiCallSpec.model_validate(_valid(prompt_template="hello {{x}}"))


def test_invalid_input_path_message():
    with pytest.raises(ValidationError, match="invalid input path: bad"):
        AiCallSpec.model_validate(_valid(inputs={"claim_id": "bad"}))


def test_invalid_json_schema_message():
    with pytest.raises(ValidationError, match="output_schema is not valid JSON Schema"):
        AiCallSpec.model_validate(_valid(output_schema={"type": 123}))


def test_effect_validates_ai_config_only_for_ai_call():
    bare = Effect.model_validate({"kind": "ai_call"})
    assert bare.ai is None
    configured = Effect.model_validate({"kind": "ai_call", "ai": _valid()})
    assert isinstance(configured.ai, AiCallSpec)
    already = Effect.model_validate(
        {"kind": "ai_call", "ai": AiCallSpec.model_validate(_valid())}
    )
    assert isinstance(already.ai, AiCallSpec)
    with pytest.raises(ValidationError, match="ai config only allowed"):
        Effect.model_validate({"kind": "notify", "ai": {"anything": True}})
    with pytest.raises(ValidationError, match="has no input"):
        Effect.model_validate(
            {"kind": "ai_call", "ai": _valid(prompt_template="hi {{missing}}")}
        )
