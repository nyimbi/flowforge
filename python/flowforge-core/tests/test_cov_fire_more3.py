import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff
from flowforge.engine.fire import _FIRING_INSTANCES, ConcurrentFireRejected
from flowforge.engine.tokens import Token

pytestmark = pytest.mark.asyncio

class _M:
    def emit(self, *a, **k): pass

async def test_fork_items_propagates_jtbd_and_exec():
    ff.reset_to_fakes()
    wd=WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"a",
        "execution":{"max_attempts":2,"backoff_seconds":1},
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"fork_items","expr":{"var":"context.items"}}]}],
    })
    inst=new_instance(wd, initial_context={"items":[1,2]})
    res = await fire(wd, inst, "go", tenant_id="t1", jtbd_id="j1", jtbd_version="1")
    assert len([e for e in res.outbox_envelopes if e.kind not in ("wf.state_changed", "wf.human_task.create", "wf.human_task.cancel")])==2
    assert res.outbox_envelopes[0].body["jtbd_id"]=="j1"
    assert res.outbox_envelopes[0].body["execution"]["max_attempts"]==2

async def test_concurrent_fire_metrics():
    ff.reset_to_fakes()
    ff.metrics=_M()
    wd=WorkflowDef.model_validate({"key":"t","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}]})
    inst=new_instance(wd)
    _FIRING_INSTANCES.add(inst.id)
    try:
        with pytest.raises(ConcurrentFireRejected):
            await fire(wd, inst, "go", tenant_id="t1")
    finally:
        _FIRING_INSTANCES.discard(inst.id)

async def test_unknown_token_metrics():
    ff.reset_to_fakes()
    ff.metrics=_M()
    wd=WorkflowDef.model_validate({"key":"t","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}]})
    inst=new_instance(wd)
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1", token_id="nope")
