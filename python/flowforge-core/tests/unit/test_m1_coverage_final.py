from __future__ import annotations

from datetime import datetime, time, timezone
import base64

from flowforge.dsl.form_spec import FormSpec, Field, FormFieldOption
from flowforge.dsl.form_validation import validate_form_values
from flowforge.dsl.workflow_def import State, Trigger
from flowforge.engine.business_time import BusinessCalendarView, business_seconds_between
from flowforge.engine.subworkflow_mapping import apply_output_mapping
from flowforge.engine.escalation import plan_escalations, EscalationRunRecord
from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
from flowforge.engine import schedule


def _spec(fields):
    return FormSpec(id="s", version="1", title="t", fields=fields)


def test_form_valid_branches():
    s = _spec([
        Field(id="e", kind="enum", options=[FormFieldOption(v="a")]),
        Field(id="s", kind="signature"),
        Field(id="f", kind="file"),
    ])
    sig = "data:image/png;base64," + base64.b64encode(b"ok").decode()
    assert validate_form_values(s, {"e": "a", "s": sig, "f": "x"}) == []


def test_state_output_valid_key_continues():
    st = State.model_validate({"name": "a", "kind": "subworkflow", "subworkflow_key": "s", "subworkflow_output": {"x": "context.y"}})
    assert st.subworkflow_output == {"x": "context.y"}


def test_trigger_valid_branches_continue():
    Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "timezone": "Europe/Berlin"})
    Trigger.model_validate({"id": "y", "kind": "once", "at": "2026-01-01T00:00:00+00:00"})


def test_business_seconds_between_no_overlap_window():
    cal = BusinessCalendarView(timezone="UTC", working_hours={0: [(time(9, 0), time(17, 0))]}, holidays=frozenset())
    start = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    assert business_seconds_between(start, end, cal) == 7200


def test_output_mapping_parent_without_context():
    out = apply_output_mapping({"x": "foo"}, {"foo": 1}, {})
    assert out["x"] == 1


def test_escalation_prior_run_not_replaced():
    esc = Escalation(trigger=EscalationTrigger(kind="sla_breach", state="a"), actions=[EscalationAction(kind="notify")], level=1, repeat=True, cooldown_seconds=600)
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    runs = [
        EscalationRunRecord(escalation_id="esc-1", run_no=2, fired_at=datetime(2026, 1, 2, tzinfo=timezone.utc)),
        EscalationRunRecord(escalation_id="esc-1", run_no=1, fired_at=due),
    ]
    out = plan_escalations([esc], trigger_kind="sla_breach", breach_due_at=due, now=datetime(2026, 1, 3, tzinfo=timezone.utc), runs=runs)
    assert out and out[0].run_no == 3


def test_schedule_validate_trigger_returns_for_non_cron():
    schedule.validate_trigger(Trigger.model_validate({"id": "x", "kind": "interval", "every_seconds": 60}))
