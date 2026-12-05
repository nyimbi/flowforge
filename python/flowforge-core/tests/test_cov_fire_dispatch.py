import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

class _BadOutbox:
    async def dispatch(self, env): raise RuntimeError("outbox boom")

class _Audit:
    async def record(self, evt): return None

async def test_main_dispatch_outbox_failure():
    ff.reset_to_fakes()
    ff.audit = _Audit()
    ff.outbox = _BadOutbox()
    wd=WorkflowDef.model_validate({
        "key":"t2","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"manual_review"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"emit_signal","signal":"x"}]}],
    })
    inst=new_instance(wd)
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1", dispatch_ports=True)
