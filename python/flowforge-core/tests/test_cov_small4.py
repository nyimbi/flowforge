import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.engine.snapshots import InMemorySnapshotStore
from flowforge.engine.tokens import Token

pytestmark = pytest.mark.asyncio

def _wd():
    return WorkflowDef.model_validate({
        "key":"m","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go"}],
    })

async def test_snapshot_clone_with_tokens():
    wd=_wd(); inst=new_instance(wd)
    inst.tokens.add(Token(id="tok1", region="r", state="a", context={"k":"v"}))
    store=InMemorySnapshotStore()
    await store.put(inst)
    got=await store.get(inst.id)
    assert got is not None
    toks=got.tokens.list()
    assert len(toks)==1
    toks[0].context["k"]="mut"
    got2=await store.get(inst.id)
    assert got2.tokens.list()[0].context["k"]=="v"
