from __future__ import annotations

import pytest

from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff

pytestmark = pytest.mark.asyncio


def _wd(guarded=False):
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "draft",
        "states": [
            {"name": "draft", "kind": "automatic"},
            {"name": "review", "kind": "manual_review", "form_spec_id": "f1"},
            {"name": "done", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t1", "from_state": "draft", "to_state": "review", "event": "begin"},
            {"id": "t2", "from_state": "review", "to_state": "done", "event": "approve",
             **({"guards": [{"kind": "expr", "expr": False}]} if guarded else {})},
            {"id": "t3", "from_state": "review", "to_state": "done", "event": "reject"},
        ],
    })


async def test_manual_review_entry_emits_create():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd)
    res = await fire(wd, inst, "begin", tenant_id="t1")
    creates = [e for e in res.outbox_envelopes if e.kind == "wf.human_task.create"]
    assert len(creates) == 1
    body = creates[0].body
    assert body["state"] == "review"
    assert body["form_spec_id"] == "f1"
    assert body["allowed_events"] == ["approve", "reject"]
    assert creates[0].dedupe_key.startswith("htask:")


async def test_leaving_emits_cancel():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd)
    await fire(wd, inst, "begin", tenant_id="t1")
    res = await fire(wd, inst, "approve", tenant_id="t1")
    cancels = [e for e in res.outbox_envelopes if e.kind == "wf.human_task.cancel"]
    assert len(cancels) == 1
    assert cancels[0].body["state"] == "review"
    assert cancels[0].dedupe_key.startswith("htask-cancel:")


async def test_blocked_fire_emits_nothing():
    ff.reset_to_fakes()
    wd = _wd(guarded=True)
    inst = new_instance(wd)
    await fire(wd, inst, "begin", tenant_id="t1")
    res = await fire(wd, inst, "approve", tenant_id="t1")
    assert res.matched_transition_id is None
    assert not [e for e in res.outbox_envelopes if e.kind.startswith("wf.human_task")]


@pytest.mark.asyncio
async def test_subworkflow_timeout_arms_timer():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "automatic"},
            {"name": "sub", "kind": "subworkflow", "subworkflow_key": "child", "subworkflow_timeout_seconds": 3600},
        ],
        "transitions": [{"id": "t0", "from_state": "start", "to_state": "sub", "event": "begin"}],
    })
    inst = new_instance(wd)
    res = await fire(wd, inst, "begin", tenant_id="t1")
    armed = [e for e in res.outbox_envelopes if e.kind == "wf.timer.armed" and e.body.get("kind") == "subworkflow_timeout"]
    assert len(armed) == 1
    assert armed[0].body["event"] == "subworkflow_timeout"
