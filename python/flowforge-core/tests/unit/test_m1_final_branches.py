from __future__ import annotations

from datetime import datetime, time, timezone

from flowforge.dsl import WorkflowDef
from flowforge.engine import fire, new_instance
from flowforge.engine.business_time import BusinessCalendarView, business_seconds_between
from flowforge.engine.subworkflow_mapping import apply_output_mapping
from flowforge.dsl.workflow_def import Escalation, EscalationTrigger
from flowforge import config as ff
import pytest




def _wd(close):
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "manual_review"},
            {"name": "a", "kind": "subworkflow", "subworkflow_key": "sub", "subworkflow_close": close},
            {"name": "b", "kind": "terminal_success"},
        ],
        "transitions": [
            {"id": "t0", "from_state": "start", "to_state": "a", "event": "begin"},
            {"id": "t1", "from_state": "a", "to_state": "b", "event": "done"},
        ],
    })


@pytest.mark.asyncio
async def test_subworkflow_cancel_envelope():
    ff.reset_to_fakes()
    wd = _wd("terminate")
    inst = new_instance(wd)
    await fire(wd, inst, "begin", tenant_id="t1")
    res = await fire(wd, inst, "done", tenant_id="t1")
    assert any(e.kind == "wf.subworkflow.cancel" for e in res.outbox_envelopes)


@pytest.mark.asyncio
async def test_subworkflow_depth_limit():
    ff.reset_to_fakes()
    wd = _wd("request_cancel")
    inst = new_instance(wd, initial_context={"__subworkflow_depth__": 5})
    result = await fire(wd, inst, "begin", tenant_id="t1")
    failures = [e for e in result.outbox_envelopes if e.kind == "wf.subworkflow.fail_local"]
    assert len(failures) == 1
    assert failures[0].body["reason"] == "depth_exceeded"
    assert not any(e.kind == "wf.subworkflow.start" for e in result.outbox_envelopes)


def test_escalation_without_state():
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "manual_review"}],
        "escalations": [{"trigger": {"kind": "manual"}}],
    })
    assert wd.escalations[0].trigger.state is None


def test_business_seconds_between_non_overlap():
    cal = BusinessCalendarView(
        timezone="UTC",
        working_hours={0: [(time(9, 0), time(10, 0)), (time(12, 0), time(13, 0))]},
        holidays=frozenset(),
    )
    start = datetime(2026, 6, 1, 10, 30, tzinfo=timezone.utc)
    end = datetime(2026, 6, 1, 11, 30, tzinfo=timezone.utc)
    assert business_seconds_between(start, end, cal) == 0


def test_output_mapping_with_context_key():
    out = apply_output_mapping({"x": "foo"}, {"foo": 1}, {"context": {"keep": 2}})
    assert out["x"] == 1
    assert out["context"]["keep"] == 2


@pytest.mark.asyncio
async def test_sla_without_breach_seconds():
    ff.reset_to_fakes()
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [
            {"name": "start", "kind": "manual_review"},
            {"name": "a", "kind": "manual_review", "sla": {"warn_pct": 80}},
        ],
        "transitions": [{"id": "t1", "from_state": "start", "to_state": "a", "event": "go"}],
    })
    inst = new_instance(wd)
    res = await fire(wd, inst, "go", tenant_id="t1")
    assert not [e for e in res.outbox_envelopes if e.kind == "wf.timer.armed"]


def test_input_mapping_creates_context():
    from flowforge.engine.subworkflow_mapping import apply_input_mapping
    out = apply_input_mapping({"context.x": "foo"}, {"foo": 1})
    assert out["context"]["x"] == 1


def test_trigger_construct_branches():
    from flowforge.dsl.workflow_def import Trigger
    t = Trigger.model_construct(id="x", kind="cron", expr=None, every_seconds=None, at=None, timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    with pytest.raises(ValueError, match="cron trigger needs expr only"):
        t._check_kind()
    t2 = Trigger.model_construct(id="y", kind="bogus", expr=None, every_seconds=None, at=None, timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    t2._check_kind()
