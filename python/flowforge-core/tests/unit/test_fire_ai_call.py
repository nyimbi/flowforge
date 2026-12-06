"""U7-3: ai_call fire envelopes and waiting semantics."""

from __future__ import annotations

import pytest

from flowforge import config as ff
from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance


def _wd():
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "automatic"},
            {"name": "waiting", "kind": "ai_call", "ai": {
                "prompt_template": "Summarise {{doc}}",
                "inputs": {"doc": "context.doc"},
                "output_schema": {"type": "object", "properties": {"score": {"type": "number"}}},
            }},
            {"name": "done", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t0", "from_state": "a", "to_state": "waiting", "event": "begin",
             "effects": [{"kind": "ai_call", "template": "Summarise {{doc}}", "ai": {
                 "prompt_template": "Summarise {{doc}}",
                 "inputs": {"doc": "context.doc"},
                 "output_schema": {"type": "object", "properties": {"score": {"type": "number"}}},
             }}]},
            {"id": "t1", "from_state": "waiting", "to_state": "done", "event": "ai_result"},
            {"id": "t2", "from_state": "waiting", "to_state": "done", "event": "other"},
        ],
    })


@pytest.mark.asyncio
async def test_entering_emits_call():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd, initial_context={"doc": "hello"})
    result = await fire(wd, inst, "begin", tenant_id="t1")
    calls = [e for e in result.outbox_envelopes if e.kind == "wf.ai.call"]
    assert len(calls) == 1
    assert {
        "instance_id", "def_key", "state", "seq", "call_id", "prompt", "ai",
    } <= set(calls[0].body)
    assert calls[0].dedupe_key == calls[0].body["call_id"]


@pytest.mark.asyncio
async def test_call_id_stored_in_context():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd, initial_context={"doc": "hello"})
    await fire(wd, inst, "begin", tenant_id="t1")
    assert inst.context["__ai_call_id__"].startswith("ai:")
    result = await fire(wd, inst, "ai_result", tenant_id="t1")
    assert result.instance.state == "done"
    assert "__ai_call_id__" not in result.instance.context


@pytest.mark.asyncio
async def test_leaving_without_result_is_allowed_only_by_declared_events():
    ff.reset_to_fakes()
    wd = _wd()
    inst = new_instance(wd, initial_context={"doc": "hello"})
    await fire(wd, inst, "begin", tenant_id="t1")
    result = await fire(wd, inst, "other", tenant_id="t1")
    assert result.blocked is not None
    assert result.blocked.reason == "awaiting_ai_result"
    assert result.instance.state == "waiting"
