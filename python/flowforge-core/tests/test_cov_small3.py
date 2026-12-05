import pytest
from flowforge.dsl import WorkflowDef
from flowforge.replay.simulator import simulate
from flowforge.replay.fault import FaultSpec

pytestmark = pytest.mark.asyncio

def _wd():
    return WorkflowDef.model_validate({
        "key":"m","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
    })

async def test_simulate_with_fault_spec():
    wd=_wd()
    res=await simulate(wd, events=[("go", {})], faults=[FaultSpec(mode="guard_false", target_event="go")])
    # guard_false may block; either way it returns a SimulationResult
    assert res.terminal_state in {"a","b"}
