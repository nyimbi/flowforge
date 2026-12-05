import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance

pytestmark = pytest.mark.asyncio


def _wd():
	return WorkflowDef.model_validate({
		"key": "mapdemo",
		"version": "1.0.0",
		"subject_kind": "thing",
		"initial_state": "start",
		"states": [
			{"name": "start", "kind": "manual_review"},
			{"name": "mapped", "kind": "automatic"},
			{"name": "done", "kind": "terminal_success"},
		],
		"transitions": [
			{
				"id": "t_map",
				"from_state": "start",
				"to_state": "mapped",
				"event": "run",
				"effects": [
					{"kind": "fork_items", "expr": {"var": "event.payload.items"}, "target": "mapped"}
				],
			},
			{"id": "t_done", "from_state": "mapped", "to_state": "done", "event": "finish"},
		],
	})


async def test_fork_items_emits_one_outbox_per_item():
	wd = _wd()
	inst = new_instance(wd)
	res = await fire(wd, inst, "run", payload={"items": ["a", "b", "c"]}, tenant_id="t1")
	assert res.matched_transition_id == "t_map"
	assert len(res.outbox_envelopes) == 3
	assert [e.kind for e in res.outbox_envelopes] == ["wf.map_item", "wf.map_item", "wf.map_item"]
	assert [e.body["index"] for e in res.outbox_envelopes] == [0, 1, 2]
	assert [e.body["item"] for e in res.outbox_envelopes] == ["a", "b", "c"]
	assert all(e.body["total"] == 3 for e in res.outbox_envelopes)
