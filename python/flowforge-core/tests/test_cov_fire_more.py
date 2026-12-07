import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff
from flowforge.engine.fire import _FIRING_INSTANCES, ConcurrentFireRejected

pytestmark = pytest.mark.asyncio

async def test_concurrent_fire_rejected():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({"key":"t","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}]})
    inst=new_instance(wd)
    _FIRING_INSTANCES.add(inst.id)
    try:
        with pytest.raises(ConcurrentFireRejected):
            await fire(wd, inst, "go", tenant_id="t1")
    finally:
        _FIRING_INSTANCES.discard(inst.id)

async def test_http_call_effect():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t2","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[
            {"kind":"http_call","url":"http://x","template":"t"},
        ]}],
    })
    inst=new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    assert any(e.kind=="wf.http_call" for e in res.outbox_envelopes)

async def test_hibernate_effect_raises():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t3","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"http_call","url":"http://x"}]}],
    })
    wd.transitions[0].effects[0].kind = "hibernate"  # type: ignore[assignment]
    inst=new_instance(wd)
    result = await fire(wd, inst, "go", tenant_id="t1")
    assert "__hibernate__" in result.instance.context
