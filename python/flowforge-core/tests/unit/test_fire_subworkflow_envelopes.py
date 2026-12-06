"""U3-3: subworkflow spawn/close envelopes carry everything the host needs."""

from __future__ import annotations

import pytest

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance


def _wd():
    return WorkflowDef.model_validate({
        "key": "parent", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "automatic"},
            {"name": "waiting", "kind": "subworkflow", "subworkflow_key": "child",
             "subworkflow_close": "terminate", "subworkflow_timeout_seconds": 90,
             "subworkflow_input": {"amount": "context.claim.amount"},
             "subworkflow_output": {"approved": "context.result.amount"}},
            {"name": "done", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t0", "from_state": "start", "to_state": "waiting", "event": "begin"},
            {"id": "t1", "from_state": "waiting", "to_state": "done",
             "event": "subworkflow_complete"},
        ],
    })


def _spawn(wd, context=None):
    inst = new_instance(wd, initial_context=context or {"claim": {"amount": 500}})
    result = fire(wd, inst, "begin", tenant_id="t1")
    return result


@pytest.mark.asyncio
async def test_spawn_carries_input():
    ff.reset_to_fakes()
    result = await _spawn(_wd())
    start = next(e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start")
    assert start.body["input"] == {"amount": 500}
    assert start.body["subworkflow_key"] == "child"
    assert start.body["principal_id"] is None
    assert start.body["timeout_seconds"] == 90


@pytest.mark.asyncio
async def test_depth_increments():
    ff.reset_to_fakes()
    result = await _spawn(_wd(), {"__subworkflow_depth__": 2, "claim": {"amount": 500}})
    start = next(e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start")
    assert start.body["depth"] == 3


@pytest.mark.asyncio
async def test_depth_limit_refuses_spawn():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd, initial_context={
        "__subworkflow_depth__": 5, "claim": {"amount": 500},
    })
    result = await fire(wd, inst, "begin", tenant_id="t1")
    assert not any(e.kind == "wf.subworkflow.start" for e in result.outbox_envelopes)
    failures = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.fail_local"]
    assert len(failures) == 1
    assert failures[0].body["reason"] == "depth_exceeded"
    assert inst.context["__subworkflow__"]["failure"] == {"reason": "depth_exceeded"}


@pytest.mark.asyncio
async def test_leaving_emits_close():
    ff.reset_to_fakes()
    wd = _wd()
    result = await _spawn(wd)
    inst = result.instance
    leaving = await fire(wd, inst, "subworkflow_complete", tenant_id="t1")
    closes = [e for e in leaving.outbox_envelopes if e.kind == "wf.subworkflow.close"]
    assert len(closes) == 1
    assert closes[0].body["policy"] == "terminate"
    assert closes[0].body["parent_state"] == "waiting"
    assert closes[0].dedupe_key.startswith("sub:close:")


@pytest.mark.asyncio
async def test_keys_unchanged():
    ff.reset_to_fakes()
    result = await _spawn(_wd())
    start = next(e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.start")
    assert start.body["parent_instance_id"] == result.instance.id
    assert start.body["parent_def_key"] == "parent"
    assert start.body["subworkflow_key"] == "child"
    assert start.body["return_state"] == "waiting"
    assert start.dedupe_key == (
        f"sub:start:{result.instance.id}:{result.instance.seq}:waiting"
    )
