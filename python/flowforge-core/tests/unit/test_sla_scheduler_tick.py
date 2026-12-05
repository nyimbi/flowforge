from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
from flowforge.engine.escalation import EscalationRunRecord
from flowforge.engine.sla_scheduler import escalation_tick


def test_escalation_tick_returns_runs():
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    esc = Escalation(
        trigger=EscalationTrigger(kind="sla_breach", state="a"),
        actions=[EscalationAction(kind="notify")],
        level=1,
        after_seconds=0,
        repeat=False,
        cooldown_seconds=600,
    )
    inst = {
        "instance_id": "i1",
        "escalations": [esc],
        "trigger_kind": "sla_breach",
        "breach_due_at": due,
        "runs": [],
    }
    now = due
    res = escalation_tick(now, [inst])
    assert len(res) == 1
    assert res[0]["instance_id"] == "i1"
