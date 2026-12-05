"""Every applied transition emits a wf.state_changed outbox envelope.

The envelope is the realtime source: hosts persist it with the state, and an
outbox worker delivers it to subscribers. Blocked and duplicate requests
change nothing, so they emit nothing.
"""

from __future__ import annotations

from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import fire, new_instance
from flowforge.engine.request import FireRequest, fire_request


def _wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "review", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "submit", "event": "submit", "from_state": "draft", "to_state": "review"},
			{"id": "approve", "event": "approve", "from_state": "review", "to_state": "done"},
		],
	})


def _state_changed(result):
	return [e for e in result.outbox_envelopes if e.kind == "wf.state_changed"]


async def test_an_applied_transition_emits_one_state_change_envelope() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "submit", tenant_id="t1")
	(envelope,) = _state_changed(result)
	assert envelope.tenant_id == "t1"
	assert envelope.correlation_id == inst.id
	assert envelope.body["instance_id"] == inst.id
	assert envelope.body["from_state"] == "draft"
	assert envelope.body["to_state"] == "review"
	assert envelope.body["transition_id"] == "submit"
	assert envelope.body["event"] == "submit"
	assert envelope.body["terminal"] is False


async def test_a_terminal_transition_is_marked_terminal() -> None:
	wd = _wd()
	inst = new_instance(wd)
	await fire(wd, inst, "submit", tenant_id="t1")
	await fire(wd, inst, "submit", tenant_id="t1")
	result = await fire(wd, inst, "approve", tenant_id="t1")
	(envelope,) = _state_changed(result)
	assert envelope.body["terminal"] is True


async def test_a_blocked_fire_emits_no_state_change() -> None:
	wd = _wd()
	inst = new_instance(wd)
	result = await fire(wd, inst, "no_such_event", tenant_id="t1")
	assert result.blocked is not None
	assert _state_changed(result) == []


async def test_a_duplicate_request_emits_no_state_change() -> None:
	wd = _wd()
	inst = new_instance(wd)
	req = FireRequest(event="submit", tenant_id="t1", idempotency_key="k-1")
	await fire_request(wd, inst, req)
	again = await fire_request(wd, inst, req)
	assert again.duplicate is True
	assert _state_changed(again) == []
