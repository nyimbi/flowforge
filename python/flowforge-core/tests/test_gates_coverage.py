import pytest
from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.ports.types import Principal

pytestmark = pytest.mark.asyncio


def _base(states, transitions):
	return WorkflowDef.model_validate({
		"key":"g","version":"1","subject_kind":"s","initial_state":"draft",
		"states":states,"transitions":transitions,
	})


async def test_expr_gate_blocks_then_allows():
	ff.reset_to_fakes()
	wd=_base(
		[{"name":"draft","kind":"manual_review"},{"name":"done","kind":"terminal_success"}],
		[{"id":"t1","from_state":"draft","to_state":"done","event":"go","gates":[{"kind":"expr","expr":{"==":[1,2]}}]}],
	)
	inst=new_instance(wd)
	res=await fire(wd, inst, "go", tenant_id="t1")
	assert res.matched_transition_id is None
	assert res.blocked and res.blocked.reason == "gate_blocked"


async def test_permission_gate_system_principal_passes():
	ff.reset_to_fakes()
	wd=_base(
		[{"name":"draft","kind":"manual_review"},{"name":"done","kind":"terminal_success"}],
		[{"id":"t1","from_state":"draft","to_state":"done","event":"go","gates":[{"kind":"permission","permission":"x.y"}]}],
	)
	inst=new_instance(wd)
	res=await fire(wd, inst, "go", tenant_id="t1", principal=Principal(user_id="sys", is_system=True))
	assert res.new_state == "done"


async def test_permission_gate_no_principal_denied():
	ff.reset_to_fakes()
	wd=_base(
		[{"name":"draft","kind":"manual_review"},{"name":"done","kind":"terminal_success"}],
		[{"id":"t1","from_state":"draft","to_state":"done","event":"go","gates":[{"kind":"permission","permission":"x.y"}]}],
	)
	inst=new_instance(wd)
	with pytest.raises(Exception) as ei:
		await fire(wd, inst, "go", tenant_id="t1")
	assert "requires an authenticated principal" in str(ei.value)
