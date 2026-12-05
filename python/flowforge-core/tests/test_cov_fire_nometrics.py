import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff
from flowforge.engine.fire import _FIRING_INSTANCES, ConcurrentFireRejected
from flowforge.engine.tokens import Token

pytestmark = pytest.mark.asyncio

def _wd():
    return WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
    })

async def test_concurrent_fire_no_metrics():
    ff.reset_to_fakes()
    cfg=ff.current(); cfg.metrics=None
    wd=_wd(); inst=new_instance(wd)
    _FIRING_INSTANCES.add(inst.id)
    try:
        with pytest.raises(ConcurrentFireRejected):
            await fire(wd, inst, "go", tenant_id="t1")
    finally:
        _FIRING_INSTANCES.discard(inst.id)

async def test_unknown_token_no_metrics():
    ff.reset_to_fakes()
    cfg=ff.current(); cfg.metrics=None
    wd=_wd(); inst=new_instance(wd)
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1", token_id="nope")

async def test_fire_no_metrics_histogram():
    ff.reset_to_fakes()
    cfg=ff.current(); cfg.metrics=None
    wd=_wd(); inst=new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    assert res.matched_transition_id=="t1"
