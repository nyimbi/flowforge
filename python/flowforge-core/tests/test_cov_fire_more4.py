import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

class _M:
    def emit(self, *a, **k): pass
    def record_histogram(self, *a, **k): raise RuntimeError("boom")

class _Span:
    def set_attribute(self, *a, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

class _Tracing:
    def start_span(self, *a, **k): return _Span()

async def test_fire_histogram_exception():
    ff.reset_to_fakes()
    cfg=ff.current(); cfg.metrics=_M()
    wd=WorkflowDef.model_validate({"key":"t","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}]})
    inst=new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    assert res.matched_transition_id == "t1"

async def test_fire_with_tracing():
    ff.reset_to_fakes()
    cfg=ff.current(); cfg.tracing=_Tracing()
    wd=WorkflowDef.model_validate({"key":"t","version":"1","subject_kind":"s","initial_state":"a","states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],"transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}]})
    inst=new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1", jtbd_id="j", jtbd_version="1")
    assert res.matched_transition_id == "t1"
