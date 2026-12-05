import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff

pytestmark = pytest.mark.asyncio

def _wd():
    return WorkflowDef.model_validate({
        "key":"t","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
    })

async def test_fire_token_unknown_raises():
    ff.reset_to_fakes()
    wd=_wd(); inst=new_instance(wd)
    with pytest.raises(Exception):
        await fire(wd, inst, "go", tenant_id="t1", token_id="nope")

async def test_fire_token_disabled(monkeypatch):
    ff.reset_to_fakes()
    wd=_wd(); inst=new_instance(wd)
    monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED","0")
    with pytest.raises(ValueError):
        await fire(wd, inst, "go", tenant_id="t1", token_id="tok")
