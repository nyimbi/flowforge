import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.tokens import Token
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

async def test_primary_fire_blocked_when_tokens_live():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({"key":"t","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}]})
    inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="a", context={}))
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1")

async def test_fork_dispatch_on_enter_parallel_fork():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t2","version":"1","subject_kind":"s","initial_state":"start",
        "metadata":{"engine_features":["parallel_fork"]},
        "states":[
            {"name":"start","kind":"manual_review"},
            {"name":"fork","kind":"parallel_fork"},
            {"name":"b1","kind":"manual_review"},
            {"name":"b2","kind":"manual_review"},
        ],
        "transitions":[
            {"id":"to_fork","from_state":"start","to_state":"fork","event":"go"},
            {"id":"f1","from_state":"fork","to_state":"b1","event":"branch"},
            {"id":"f2","from_state":"fork","to_state":"b2","event":"branch"},
        ],
    })
    inst=new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    assert res.new_state == "fork"
    assert len(inst.tokens.list()) == 2
