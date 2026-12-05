"""The JSON schema must describe exactly what the pydantic DSL models accept.

``flowforge validate`` checks documents against the JSON schema with
``additionalProperties: false``, so any field or kind the models accept but
the schema omits is rejected before the engine sees it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

from flowforge.dsl import workflow_def as wd_mod
from flowforge.dsl.workflow_def import Effect, Gate, State, WorkflowDef

SCHEMA_PATH = (
	Path(__file__).resolve().parents[2]
	/ "src"
	/ "flowforge"
	/ "dsl"
	/ "schema"
	/ "workflow_def.schema.json"
)


def _schema() -> dict:
	return json.loads(SCHEMA_PATH.read_text())


def _enum(prop: dict) -> set[str]:
	return set(prop["enum"])


def test_state_kinds_match_model() -> None:
	schema_kinds = _enum(_schema()["$defs"]["state"]["properties"]["kind"])
	assert schema_kinds == set(get_args(wd_mod.StateKind))


def test_gate_kinds_match_model() -> None:
	schema_kinds = _enum(_schema()["$defs"]["gate"]["properties"]["kind"])
	assert schema_kinds == set(get_args(wd_mod.GateKind))


def test_effect_kinds_match_model() -> None:
	schema_kinds = _enum(_schema()["$defs"]["effect"]["properties"]["kind"])
	assert schema_kinds == set(get_args(wd_mod.EffectKind))


def test_top_level_fields_match_model() -> None:
	assert set(_schema()["properties"]) == set(WorkflowDef.model_fields)


def test_state_fields_match_model() -> None:
	assert set(_schema()["$defs"]["state"]["properties"]) == set(State.model_fields)


def test_gate_fields_match_model() -> None:
	assert set(_schema()["$defs"]["gate"]["properties"]) == set(Gate.model_fields)


def test_effect_fields_match_model() -> None:
	assert set(_schema()["$defs"]["effect"]["properties"]) == set(Effect.model_fields)
