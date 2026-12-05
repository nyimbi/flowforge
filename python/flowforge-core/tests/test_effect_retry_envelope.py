"""Effect-level ``retry`` reaches the outbox envelope and overrides the workflow policy.

Each case fires a real transition and inspects the envelope the engine emits.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import fire, new_instance


def _wd(*, effect: dict, execution: dict | None = None) -> WorkflowDef:
	raw: dict = {
		"key": "retry_demo",
		"version": "1.0.0",
		"subject_kind": "thing",
		"initial_state": "open",
		"states": [
			{"name": "open", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{
				"id": "finish",
				"event": "finish",
				"from_state": "open",
				"to_state": "done",
				"priority": 0,
				"guards": [],
				"effects": [effect],
			}
		],
	}
	if execution is not None:
		raw["execution"] = execution
	return WorkflowDef.model_validate(raw)


async def _notify_execution(wd: WorkflowDef) -> dict | None:
	inst = new_instance(wd)
	result = await fire(wd, inst, "finish")
	(envelope,) = [e for e in result.outbox_envelopes if e.kind == "wf.notify"]
	return envelope.body.get("execution")


async def test_effect_retry_is_carried_on_the_envelope() -> None:
	wd = _wd(effect={
		"kind": "notify",
		"template": "t",
		"retry": {
			"max_attempts": 5,
			"backoff_seconds": 30,
			"backoff_multiplier": 2.0,
			"max_backoff_seconds": 120,
		},
	})
	assert await _notify_execution(wd) == {
		"max_attempts": 5,
		"backoff_seconds": 30,
		"backoff_multiplier": 2.0,
		"max_backoff_seconds": 120,
	}


async def test_effect_retry_overrides_the_workflow_policy_and_keeps_its_other_fields() -> None:
	wd = _wd(
		effect={"kind": "notify", "template": "t", "retry": {"max_attempts": 5}},
		execution={"max_attempts": 2, "backoff_seconds": 7, "timeout_seconds": 9},
	)
	execution = await _notify_execution(wd)
	assert execution is not None
	assert execution["max_attempts"] == 5
	assert execution["backoff_seconds"] == 7
	assert execution["timeout_seconds"] == 9


async def test_workflow_policy_applies_when_the_effect_has_no_retry() -> None:
	wd = _wd(
		effect={"kind": "notify", "template": "t"},
		execution={"max_attempts": 2, "backoff_seconds": 7},
	)
	execution = await _notify_execution(wd)
	assert execution is not None
	assert execution["max_attempts"] == 2
	assert execution["backoff_seconds"] == 7


async def test_no_policy_anywhere_leaves_the_envelope_without_execution() -> None:
	wd = _wd(effect={"kind": "notify", "template": "t"})
	assert await _notify_execution(wd) is None


@pytest.mark.parametrize(
	"retry",
	[
		{"backoff_multiplier": 0.5},
		{"max_attempts": 0},
		{"max_backoff_seconds": -1},
	],
)
def test_retry_bounds_are_enforced_at_definition_time(retry: dict) -> None:
	with pytest.raises(ValidationError):
		_wd(effect={"kind": "notify", "template": "t", "retry": retry})


async def test_http_call_envelope_carries_the_effect_retry() -> None:
	wd = _wd(effect={
		"kind": "http_call",
		"url": "https://hook.example/x",
		"retry": {"max_attempts": 4, "backoff_seconds": 15},
	})
	inst = new_instance(wd)
	result = await fire(wd, inst, "finish")
	(envelope,) = [e for e in result.outbox_envelopes if e.kind == "wf.http_call"]
	assert envelope.body["execution"]["max_attempts"] == 4
	assert envelope.body["execution"]["backoff_seconds"] == 15


def test_retry_on_an_effect_that_emits_no_envelope_is_warned() -> None:
	from flowforge.compiler.validator import validate

	raw = {
		"key": "retry_demo",
		"version": "1.0.0",
		"subject_kind": "thing",
		"initial_state": "open",
		"states": [
			{"name": "open", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [{
			"id": "finish", "event": "finish", "from_state": "open", "to_state": "done",
			"effects": [{"kind": "set", "target": "x", "expr": 1, "retry": {"max_attempts": 2}}],
		}],
	}
	report = validate(raw)
	assert any("retry" in w and "set" in w for w in report.warnings)


def test_retry_on_an_envelope_effect_is_not_warned() -> None:
	from flowforge.compiler.validator import validate

	raw = {
		"key": "retry_demo",
		"version": "1.0.0",
		"subject_kind": "thing",
		"initial_state": "open",
		"states": [
			{"name": "open", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [{
			"id": "finish", "event": "finish", "from_state": "open", "to_state": "done",
			"effects": [{"kind": "notify", "template": "t", "retry": {"max_attempts": 2}}],
		}],
	}
	report = validate(raw)
	assert not any("retry" in w for w in report.warnings)
