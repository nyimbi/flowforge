import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance

pytestmark = pytest.mark.asyncio


def _wd():
	return WorkflowDef.model_validate({
		"key": "explain",
		"version": "1.0.0",
		"subject_kind": "thing",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "review", "kind": "manual_review"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "t1", "from_state": "draft", "to_state": "review", "event": "submit"},
			{"id": "t2", "from_state": "review", "to_state": "done", "event": "approve"},
		],
	})


async def test_fire_no_match_returns_blocked_reason_and_available_events():
	wd = _wd()
	inst = new_instance(wd)
	res = await fire(wd, inst, "approve", tenant_id="t1")
	assert res.matched_transition_id is None
	assert res.blocked is not None
	assert res.blocked.reason == "no_matching_transition"
	assert res.blocked.state == "draft"
	assert res.blocked.event == "approve"
	assert res.blocked.available_events == ["submit"]

async def test_fire_guard_blocked_reports_reason():
	from flowforge import config as ff
	ff.reset_to_fakes()
	wd = WorkflowDef.model_validate({
		"key":"explain2","version":"1.0.0","subject_kind":"thing","initial_state":"draft",
		"states":[{"name":"draft","kind":"manual_review"},{"name":"done","kind":"terminal_success"}],
		"transitions":[{"id":"t1","from_state":"draft","to_state":"done","event":"go","guards":[{"kind":"expr","expr":False}]}],
	})
	inst=new_instance(wd)
	res=await fire(wd, inst, "go", tenant_id="t1")
	assert res.blocked is not None
	assert res.blocked.reason == "guard_blocked"

async def test_fire_gate_blocked_reports_gate_denial():
	from flowforge import config as ff
	ff.reset_to_fakes()
	wd = WorkflowDef.model_validate({
		"key":"explain3","version":"1.0.0","subject_kind":"thing","initial_state":"draft",
		"states":[{"name":"draft","kind":"manual_review"},{"name":"done","kind":"terminal_success"}],
		"transitions":[{"id":"t1","from_state":"draft","to_state":"done","event":"go","gates":[{"kind":"expr","expr":False}]}],
	})
	inst=new_instance(wd)
	res=await fire(wd, inst, "go", tenant_id="t1")
	assert res.blocked is not None
	assert res.blocked.reason == "gate_blocked"
	assert res.blocked.gate_denials and res.blocked.gate_denials[0]["transition_id"] == "t1"
