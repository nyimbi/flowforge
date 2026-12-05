import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.tokens import Token
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

class _BadOutbox:
    async def dispatch(self, env): raise RuntimeError("outbox boom")

class _Audit:
    async def record(self, evt): return None

class _BadAudit:
    async def record(self, evt): raise RuntimeError("audit boom")

def _wd():
    return WorkflowDef.model_validate({
        "key":"t2","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"manual_review"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"emit_signal","signal":"x"}]}],
    })

async def test_token_dispatch_outbox_failure():
    ff.reset_to_fakes()
    ff.audit = _Audit(); ff.outbox = _BadOutbox()
    inst=new_instance(_wd())
    inst.tokens.add(Token(id="tok1", region="r1", state="a", context={}))
    with pytest.raises(Exception):
        await fire(_wd(), inst, "go", tenant_id="t1", token_id="tok1", dispatch_ports=True)

async def test_token_dispatch_audit_failure():
    ff.reset_to_fakes()
    ff.audit = _BadAudit(); ff.outbox = _BadOutbox()
    inst=new_instance(_wd())
    inst.tokens.add(Token(id="tok1", region="r1", state="a", context={}))
    with pytest.raises(Exception):
        await fire(_wd(), inst, "go", tenant_id="t1", token_id="tok1", dispatch_ports=True)
