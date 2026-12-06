"""M2 engine-side named cases from the sota-parity spec."""

from __future__ import annotations

import pytest

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance


def _wd(*, guard=False):
    transition = {
        "id": "t1", "from_state": "a", "to_state": "b", "event": "go",
    }
    if guard:
        transition["guards"] = [{"kind": "expr", "expr": {"==": [1, 2]}}]
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "manual_review"},
            {"name": "b", "kind": "terminal_success"},
        ],
        "transitions": [transition],
    })


@pytest.mark.asyncio
async def test_blocked_fire_rolls_back():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd, initial_context={"keep": 1})
    before = (inst.state, dict(inst.context), list(inst.history))
    result = await fire(wd, inst, "unknown-event", tenant_id="t1")
    assert result.blocked is not None
    assert (inst.state, inst.context, inst.history) == before
    assert result.outbox_envelopes == []


@pytest.mark.asyncio
async def test_rejected_fire_emits_nothing():
    ff.reset_to_fakes()
    wd = _wd(guard=True)
    inst = new_instance(wd)
    result = await fire(wd, inst, "go", tenant_id="t1")
    assert result.blocked is not None
    assert result.outbox_envelopes == []
    assert inst.state == "a"
