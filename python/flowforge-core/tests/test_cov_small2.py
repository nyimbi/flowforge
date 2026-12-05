import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.engine.migration import migrate_instance, StateMigrationError
from flowforge.engine.snapshots import InMemorySnapshotStore
from flowforge.replay.simulator import simulate

pytestmark = pytest.mark.asyncio

def _wd(version="1.0.0", states=None, transitions=None):
	return WorkflowDef.model_validate({
		"key":"m","version":version,"subject_kind":"s","initial_state":"a",
		"states": states or [{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
		"transitions": transitions or [{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
	})

async def test_snapshot_store_clone_and_missing():
	wd=_wd(); inst=new_instance(wd)
	store=InMemorySnapshotStore()
	await store.put(inst)
	got=await store.get(inst.id)
	assert got is not None
	got.context["x"]=1
	got2=await store.get(inst.id)
	assert "x" not in got2.context
	assert await store.get("missing") is None

async def test_migration_invalid_mapping_target():
	wd1=_wd("1.0.0")
	wd2=_wd("2.0.0", states=[{"name":"x","kind":"terminal_success"}], transitions=[])
	inst=new_instance(wd1)
	with pytest.raises(StateMigrationError):
		migrate_instance(wd1, wd2, inst, state_mapping={"a":"nope"})

async def test_simulate_no_match():
	wd=_wd()
	res=await simulate(wd, events=[("nope", {})])
	assert res.terminal_state == "a"
	assert res.fire_results[0].matched_transition_id is None
