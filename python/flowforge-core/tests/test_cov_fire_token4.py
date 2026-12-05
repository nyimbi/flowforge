import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.tokens import Token
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

async def test_token_gate_denied_then_pass():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[
            {"id":"t1","from_state":"a","to_state":"b","event":"go","priority":1,"gates":[{"kind":"expr","expr":False}]},
            {"id":"t2","from_state":"a","to_state":"b","event":"go","priority":0},
        ],
    })
    inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="a", context={}))
    res = await fire(wd, inst, "go", tenant_id="t1", token_id="tok1")
    assert res.matched_transition_id == "t2"

async def test_token_gate_permission_denied_raises():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key":"t2","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[
            {"id":"t1","from_state":"a","to_state":"b","event":"go","gates":[{"kind":"permission","permission":"x.y"}]},
        ],
    })
    inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="a", context={}))
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1", token_id="tok1")
