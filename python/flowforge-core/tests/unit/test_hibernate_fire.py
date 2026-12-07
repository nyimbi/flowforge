"""U01: hibernate state and effect are executable."""

from __future__ import annotations

from datetime import timedelta

import pytest

from flowforge import config as ff
from flowforge.compiler.validator import validate
from flowforge.dsl import WorkflowDef
from flowforge.engine import begin_hibernate, fire, new_instance


def _wd(*, seconds: int | None = 60, effect: bool = False) -> WorkflowDef:
    state = {"name": "b", "kind": "hibernate"}
    if seconds is not None:
        state["hibernate_seconds"] = seconds
    effects = [{"kind": "hibernate", "hibernate_seconds": 10}] if effect else []
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "automatic"}, state,
            {"name": "c", "kind": "terminal_success"},
        ],
        "transitions": [
            {
                "id": "t1", "from_state": "a", "to_state": "b", "event": "go",
                "effects": effects,
            },
            {"id": "t2", "from_state": "b", "to_state": "c", "event": "wake"},
        ],
    })


@pytest.mark.asyncio
async def test_hibernate_state_executes():
    ff.reset_to_fakes()
    wd = _wd(seconds=60)
    inst = new_instance(wd)
    result = await fire(wd, inst, "go", tenant_id="t1")
    assert result.instance.state == "b"
    assert result.instance.context["__hibernate__"]["status"] == "waiting"
    envelopes = [e for e in result.outbox_envelopes if e.kind == "wf.timer.armed"]
    assert len(envelopes) == 1
    assert envelopes[0].body["kind"] == "hibernate"
    assert envelopes[0].body["event"] == "wake"


@pytest.mark.asyncio
async def test_hibernate_zero_waits_for_event():
    ff.reset_to_fakes()
    wd = _wd(seconds=0)
    inst = new_instance(wd)
    result = await fire(wd, inst, "go", tenant_id="t1")
    assert not [e for e in result.outbox_envelopes if e.kind == "wf.timer.armed"]
    inst.state = "b"
    woken = await fire(wd, inst, "wake", tenant_id="t1")
    assert woken.blocked is None
    assert inst.context["__hibernate__"]["status"] == "awake"


@pytest.mark.asyncio
async def test_hibernate_early_wake_blocked():
    ff.reset_to_fakes()
    wd = _wd(seconds=3600)
    inst = new_instance(wd)
    inst.state = "b"
    state_def = next(s for s in wd.states if s.name == "b")
    record = begin_hibernate(inst, state_def)
    assert record.wake_at is not None
    result = await fire(wd, inst, "wake", tenant_id="t1")
    assert result.blocked is not None
    assert result.blocked.reason == "hibernate_pending"


@pytest.mark.asyncio
async def test_hibernate_effect_marker():
    ff.reset_to_fakes()
    wd = _wd(seconds=None, effect=True)
    inst = new_instance(wd)
    result = await fire(wd, inst, "go", tenant_id="t1")
    assert result.instance.context["__hibernate__"]["hibernate_seconds"] == 10
    assert any(a.kind == "hibernate.armed" for a in result.audit_events)
    assert any(e.kind == "wf.timer.armed" for e in result.outbox_envelopes)


def test_hibernate_bad_field():
    report = validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "automatic", "hibernate_seconds": 1}],
    })
    assert any("hibernate_seconds only allowed on hibernate states" in e for e in report.errors)


def test_hibernate_field_validation_branches():
    document = {
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "automatic"},
            {"name": "b", "kind": "hibernate", "hibernate_seconds": -1},
        ],
        "transitions": [{
            "id": "t1", "from_state": "a", "to_state": "b", "event": "go",
            "effects": [
                {"kind": "set", "target": "x", "expr": 1, "hibernate_seconds": 5},
                {"kind": "hibernate", "hibernate_seconds": -1},
                {"kind": "hibernate", "hibernate_seconds": 2},
            ],
        }, {
            "id": "t2", "from_state": "b", "to_state": "a", "event": "back",
        }],
    }
    report = validate(WorkflowDef.model_validate(document))
    joined = " | ".join(report.errors)
    assert "hibernate_seconds must be non-negative" in joined
    assert "hibernate_seconds only allowed on hibernate effects" in joined
