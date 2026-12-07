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


@pytest.mark.asyncio
async def test_leaving_timer_cancels():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "manual_review"},
            {"name": "b", "kind": "timer", "timer_seconds": 3600},
            {"name": "c", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t1", "from_state": "a", "to_state": "b", "event": "go"},
            {"id": "t2", "from_state": "b", "to_state": "c", "event": "timer_elapsed"},
        ],
    })
    from datetime import datetime, timedelta, timezone
    from flowforge.engine.timers import TIMER_KEY

    inst = new_instance(wd)
    await fire(wd, inst, "go", tenant_id="t1")
    inst.context[TIMER_KEY]["fire_at"] = (
        datetime.now(timezone.utc) - timedelta(seconds=1)
    ).isoformat()
    leaving = await fire(wd, inst, "timer_elapsed", tenant_id="t1")
    cancels = [e for e in leaving.outbox_envelopes if e.kind == "wf.timer.cancelled"]
    assert len(cancels) == 1
    assert cancels[0].body["state"] == "b"


@pytest.mark.asyncio
async def test_failed_fire_emits_nothing():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "automatic"}, {"name": "b", "kind": "terminal_success"}],
        "transitions": [{
            "id": "t1", "from_state": "a", "to_state": "b", "event": "go",
            "effects": [{"kind": "hibernate"}],
        }],
    })
    inst = new_instance(wd)
    result = await fire(wd, inst, "go", tenant_id="t1")
    assert result.instance.state == "b"
    assert result.instance.context["__hibernate__"]["hibernate_seconds"] == 0
    assert result.instance.context["__hibernate__"]["wake_at"] is None
