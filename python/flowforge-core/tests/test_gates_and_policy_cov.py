import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.ports.types import Principal


def _wd_gate():
	return WorkflowDef.model_validate({
		"key":"g","version":"1","subject_kind":"s","initial_state":"draft",
		"states":[{"name":"draft","kind":"manual_review"},{"name":"done","kind":"terminal_success"}],
		"transitions":[{"id":"t1","from_state":"draft","to_state":"done","event":"approve",
			"gates":[{"kind":"permission","permission":"x.approve"}]}],
	})


async def test_permission_gate_denied_raises():
	from flowforge import config as ff
	ff.reset_to_fakes()
	wd=_wd_gate(); inst=new_instance(wd)
	with pytest.raises(Exception):
		await fire(wd, inst, "approve", tenant_id="t1", principal=Principal(user_id="u1"))


def test_map_aggregation_index_error():
	from flowforge.engine.map_items import record_map_item_result
	with pytest.raises(IndexError):
		record_map_item_result({}, map_key="m", index=5, total=2, value=1)


def test_map_aggregation_reset_on_total_change():
	from flowforge.engine.map_items import record_map_item_result
	ctx={}
	record_map_item_result(ctx, map_key="m", index=0, total=2, value="a")
	s = record_map_item_result(ctx, map_key="m", index=0, total=3, value="b")
	assert s["total"] == 3
