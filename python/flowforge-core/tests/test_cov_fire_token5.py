import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.tokens import Token
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

class _BadM:
    def emit(self, *a, **k): raise RuntimeError("boom")

class _BadOutbox:
    async def dispatch(self, env): raise RuntimeError("outbox boom")

class _Audit:
    def __init__(self): self.events=[]
    async def record(self, evt): self.events.append(evt)

def _wd_no_outgoing():
    return WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"forked",
        "states":[
            {"name":"forked","kind":"manual_review"},
            {"name":"branch","kind":"manual_review"},
            {"name":"joined","kind":"parallel_join"},
        ],
        "transitions":[
            {"id":"to_join","from_state":"branch","to_state":"joined","event":"finish"},
        ],
    })

async def test_token_join_no_outgoing():
    ff.reset_to_fakes()
    wd=_wd_no_outgoing(); inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="branch", context={}))
    res = await fire(wd, inst, "finish", tenant_id="t1", token_id="tok1")
    assert res.new_state == "joined"

async def test_token_join_not_all_drained_metrics_exception():
    ff.reset_to_fakes()
    cfg=ff.current(); cfg.metrics=_BadM()
    wd=_wd_no_outgoing(); inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r1", state="branch", context={}))
    inst.tokens.add(Token(id="tok2", region="r1", state="branch", context={}))
    res = await fire(wd, inst, "finish", tenant_id="t1", token_id="tok1")
    assert res.matched_transition_id == "to_join"

