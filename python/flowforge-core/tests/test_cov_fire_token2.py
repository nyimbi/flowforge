import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.tokens import Token
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

def _wd():
    return WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"emit_signal","signal":"s1"}]}],
    })

async def test_fire_token_advances():
    ff.reset_to_fakes()
    wd=_wd(); inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="a", context={}))
    res = await fire(wd, inst, "go", tenant_id="t1", token_id="tok1")
    assert res.matched_transition_id == "t1"
    # token should be moved/consumed
    assert any(a.kind.endswith("token_advanced") for a in res.audit_events)

async def test_fire_token_no_match():
    ff.reset_to_fakes()
    wd=_wd(); inst=new_instance(wd)
    inst.tokens.add(Token(id="tok2", region="r1", state="a", context={}))
    res = await fire(wd, inst, "nope", tenant_id="t1", token_id="tok2")
    assert res.matched_transition_id is None
