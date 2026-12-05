import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance

pytestmark = pytest.mark.asyncio

async def test_notify_signal_execution_and_jtbd_propagation():
    wd = WorkflowDef.model_validate({
        "key":"n","version":"1","subject_kind":"s","initial_state":"a",
        "execution":{"max_attempts":2,"backoff_seconds":1},
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[
            {"kind":"notify","template":"hi"},
            {"kind":"emit_signal","signal":"sig"},
        ]}],
    })
    inst=new_instance(wd)
    res=await fire(wd, inst, "go", tenant_id="t1", jtbd_id="j1", jtbd_version="1")
    kinds=[e.kind for e in res.outbox_envelopes]
    assert "wf.notify" in kinds and "wf.signal" in kinds
    notify=[e for e in res.outbox_envelopes if e.kind=="wf.notify"][0]
    assert notify.body["jtbd_id"]=="j1"
    assert notify.body["execution"]["max_attempts"]==2
