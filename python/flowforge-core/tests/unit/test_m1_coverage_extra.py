from __future__ import annotations

from datetime import datetime, time, timezone
import base64

import pytest

from flowforge.dsl.form_spec import FormSpec, Field, FormFieldOption
from flowforge.dsl.form_validation import validate_form_values
from flowforge.dsl.workflow_def import Trigger
from flowforge.engine.schedule import validate_trigger
from flowforge.engine.business_time import (
    BusinessCalendarView, business_deadline, business_seconds_between,
    BusinessDeadlineUnreachable,
)
from flowforge.engine.escalation import plan_escalations, EscalationRunRecord
from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
from flowforge.engine.subworkflow_mapping import apply_input_mapping, apply_output_mapping


def _spec(fields):
    return FormSpec(id="s", version="1", title="t", fields=fields)


def test_form_non_string_types():
    s = _spec([Field(id="d", kind="date"), Field(id="t", kind="datetime"), Field(id="e", kind="enum")])
    errs = validate_form_values(s, {"d": 1, "t": 2, "e": "a"})
    assert any(e.field == "d" and e.code == "type" for e in errs)
    assert any(e.field == "t" and e.code == "type" for e in errs)
    assert any(e.field == "e" and e.code == "enum" for e in errs)


def test_form_signature_decode_error():
    s = _spec([Field(id="s", kind="signature")])
    errs = validate_form_values(s, {"s": "data:image/png;base64,!!!"})
    assert any(e.code == "format" for e in errs)


def test_business_deadline_across_days():
    wh = {i: [(time(9, 0), time(17, 0))] for i in range(5)}
    cal = BusinessCalendarView(timezone="Europe/London", working_hours=wh, holidays=frozenset())
    start = datetime(2026, 6, 1, 15, 0, tzinfo=timezone.utc)  # 16:00 BST
    due = business_deadline(start, 7200, cal)  # 1h left Fri + 1h Mon
    assert due > start


def test_business_deadline_unreachable():
    cal = BusinessCalendarView(timezone="UTC", working_hours={0: [(time(9, 0), time(9, 1))]}, holidays=frozenset([datetime(2026, 6, 1).date()]))
    with pytest.raises(BusinessDeadlineUnreachable):
        business_deadline(datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc), 400_000_000, cal)


def test_business_seconds_between_reversed_and_holiday():
    cal = BusinessCalendarView(
        timezone="UTC",
        working_hours={i: [(time(9, 0), time(17, 0))] for i in range(5)},
        holidays=frozenset([datetime(2026, 6, 2).date()]),
    )
    t = datetime(2026, 6, 2, 10, 0, tzinfo=timezone.utc)
    assert business_seconds_between(t, t, cal) == 0
    assert business_seconds_between(datetime(2026, 6, 3, 10, 0, tzinfo=timezone.utc), t, cal) == 0
    out = business_seconds_between(datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc), datetime(2026, 6, 4, 10, 0, tzinfo=timezone.utc), cal)
    assert out > 0


def test_escalation_last_run_replacement():
    esc = Escalation(
        trigger=EscalationTrigger(kind="sla_breach", state="a"),
        actions=[EscalationAction(kind="notify")],
        level=1, repeat=True, cooldown_seconds=600,
    )
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    runs = [
        EscalationRunRecord(escalation_id="esc-1", run_no=1, fired_at=due),
        EscalationRunRecord(escalation_id="esc-1", run_no=2, fired_at=due.fromtimestamp(due.timestamp() + 1200, tz=timezone.utc)),
    ]
    out = plan_escalations([esc], trigger_kind="sla_breach", breach_due_at=due, now=due.fromtimestamp(due.timestamp() + 2400, tz=timezone.utc), runs=runs)
    assert out and out[0].run_no == 3


def test_schedule_validate_non_cron_and_bad_expr():
    validate_trigger(Trigger.model_validate({"id": "x", "kind": "interval", "every_seconds": 60}))
    t = Trigger.model_construct(id="x", kind="cron", expr="@@@ @@@ @@@ @@@ @@@", timezone="UTC", misfire="fire_once", misfire_grace_seconds=300, enabled=True, event="scheduled", payload={})
    with pytest.raises(ValueError):
        validate_trigger(t)


def test_mapping_getattr_fallback():
    class Obj:
        foo = 5
    assert apply_input_mapping({"x": "foo"}, Obj())["x"] == 5
    class Child:
        result = 7
    assert apply_output_mapping({"y": "result"}, Child(), {})["y"] == 7
