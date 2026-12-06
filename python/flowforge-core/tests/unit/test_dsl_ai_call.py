"""U7-1: ai_call DSL spec tests (named cases from the spec table)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl.workflow_def import AiCallSpec, Effect


def _valid(**overrides):
    base = {
        "prompt_template": "Summarise {{doc}}",
        "inputs": {"doc": "context.doc.text"},
        "output_schema": {"type": "object", "properties": {"score": {"type": "number"}}},
    }
    base.update(overrides)
    return base


def test_valid_spec():
    spec = AiCallSpec.model_validate(_valid())
    assert spec.prompt_template.startswith("Summarise")
    assert spec.inputs["doc"] == "context.doc.text"


def test_missing_input():
    with pytest.raises(ValidationError, match="placeholder {{doc}} has no input"):
        AiCallSpec.model_validate(_valid(inputs={}))


def test_bad_input_path():
    with pytest.raises(ValidationError, match="invalid input path"):
        AiCallSpec.model_validate(_valid(inputs={"doc": "doc.text"}))


def test_bad_schema():
    with pytest.raises(ValidationError, match="output_schema is not valid JSON Schema"):
        AiCallSpec.model_validate(_valid(output_schema={"type": 5}))


def test_cost_cap_bounds():
    with pytest.raises(ValidationError):
        AiCallSpec.model_validate(_valid(max_cost_usd=0))
    with pytest.raises(ValidationError):
        AiCallSpec.model_validate(_valid(max_cost_usd=51))


def test_ai_on_wrong_kind():
    with pytest.raises(ValidationError):
        Effect.model_validate({"kind": "set", "ai": _valid()})


def test_review_bad_type():
    with pytest.raises(ValidationError, match="review requires string, number, boolean, enum, or date fields"):
        AiCallSpec.model_validate(_valid(
            review=True,
            output_schema={"type": "object", "properties": {"items": {"type": "array"}}},
        ))
    # Supported review property types load.
    AiCallSpec.model_validate(_valid(
        review=True,
        output_schema={"type": "object", "properties": {
            "text": {"type": "string"},
            "flag": {"type": "boolean"},
            "when": {"type": "string", "format": "date"},
            "choice": {"type": "string", "enum": ["a", "b"]},
        }},
    ))


def test_ai_state_config_validation():
    from flowforge.dsl import WorkflowDef

    with pytest.raises(ValidationError, match="ai config only allowed on ai_call states"):
        WorkflowDef.model_validate({
            "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
            "states": [{"name": "a", "kind": "manual_review", "ai": _valid()}],
            "transitions": [],
        })
    spec = AiCallSpec.model_validate(_valid())
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "ai_call", "ai": spec}],
        "transitions": [],
    })
    assert isinstance(wd.states[0].ai, AiCallSpec)
