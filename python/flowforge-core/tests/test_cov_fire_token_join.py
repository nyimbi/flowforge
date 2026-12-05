import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.tokens import Token
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

def _wd():
    return WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"forked",
        "states":[
            {"name":"forked","kind":"manual_review"},
            {"name":"branch","kind":"manual_review"},
            {"name":"joined","kind":"parallel_join"},
            {"name":"done","kind":"terminal_success"},
        ],
        "transitions":[
            {"id":"to_join","from_state":"branch","to_state":"joined","event":"finish"},
            {"id":"after_join","from_state":"joined","to_state":"done","event":"after","effects":[{"kind":"emit_signal","signal":"joined"}]},
        ],
    })

async def test_token_join_collapse():
    ff.reset_to_fakes()
    wd=_wd(); inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="branch", context={}))
    res = await fire(wd, inst, "finish", tenant_id="t1", token_id="tok1")
    assert res.matched_transition_id == "to_join"
    assert inst.state == "done" or any("join_collapsed" in a.kind for a in res.audit_events)
