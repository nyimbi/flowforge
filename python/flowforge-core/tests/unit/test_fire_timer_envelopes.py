from __future__ import annotations

import pytest

from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge import config as ff


@pytest.mark.asyncio
async def test_timer_state_emits_armed():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "manual_review"},
            {"name": "b", "kind": "timer", "timer_seconds": 3600},
        ],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })
    inst = new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    kinds = [e.kind for e in res.outbox_envelopes]
    assert "wf.timer.armed" in kinds
    env = [e for e in res.outbox_envelopes if e.kind == "wf.timer.armed"][0]
    assert env.body["event"] == "timer_elapsed"
    assert env.body["kind"] == "timer"


@pytest.mark.asyncio
async def test_sla_warn_and_breach_armed():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "manual_review"},
            {"name": "b", "kind": "manual_review", "sla": {"breach_seconds": 3600, "warn_pct": 80}},
        ],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })
    inst = new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    envs = [e for e in res.outbox_envelopes if e.kind == "wf.timer.armed"]
    kinds = sorted(e.body["kind"] for e in envs)
    assert kinds == ["sla_breach", "sla_warn"]
