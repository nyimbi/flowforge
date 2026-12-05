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
