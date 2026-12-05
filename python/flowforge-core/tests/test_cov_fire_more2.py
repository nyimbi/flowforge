import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

async def test_start_subworkflow_effect_noop():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t2","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[
            {"kind":"http_call","url":"http://x","template":"t"},
        ]}],
    })
    # mutate to start_subworkflow
    wd.transitions[0].effects[0].kind = "start_subworkflow"  # type: ignore[assignment]
    wd.transitions[0].effects[0].url = None
    inst=new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    assert res.matched_transition_id == "t1"

async def test_fork_items_bad_type():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t3","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[
            {"kind":"fork_items","expr":{"var":"x"}},
        ]}],
    })
    inst=new_instance(wd, initial_context={"x":"notalist"})
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1")

async def test_unknown_effect_kind():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t4","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[
            {"kind":"http_call","url":"http://x"},
        ]}],
    })
    wd.transitions[0].effects[0].kind = "bogus"  # type: ignore[assignment]
    inst=new_instance(wd)
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1")
