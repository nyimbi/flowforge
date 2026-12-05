from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flowforge.dsl.workflow_def import Escalation, EscalationAction, EscalationTrigger
from flowforge.engine.escalation import EscalationRunRecord, plan_escalations


def _esc(level, after, repeat=False, cooldown=600, kind="sla_breach"):
    return Escalation(
        trigger=EscalationTrigger(kind=kind, state="a"),
        actions=[EscalationAction(kind="notify")],
        level=level,
        after_seconds=after,
        repeat=repeat,
        cooldown_seconds=cooldown,
    )


def test_ladder_level_one_then_two():
    escs = [_esc(1, 0), _esc(2, 3600)]
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    r1 = plan_escalations(escs, trigger_kind="sla_breach", breach_due_at=due, now=due, runs=[])
    assert len(r1) == 1 and r1[0].run_no == 1
    r2 = plan_escalations(escs, trigger_kind="sla_breach", breach_due_at=due, now=due + timedelta(seconds=3600), runs=[])
    assert len(r2) == 1


def test_no_repeat_once():
    escs = [_esc(1, 0, repeat=False)]
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    runs = [EscalationRunRecord(escalation_id="esc-1", run_no=1, fired_at=due)]
    r = plan_escalations(escs, trigger_kind="sla_breach", breach_due_at=due, now=due + timedelta(hours=10), runs=runs)
    assert r == []


def test_repeat_respects_cooldown():
    escs = [_esc(1, 0, repeat=True, cooldown=600)]
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    last = due + timedelta(seconds=100)
    runs = [EscalationRunRecord(escalation_id="esc-1", run_no=1, fired_at=last)]
    r1 = plan_escalations(escs, trigger_kind="sla_breach", breach_due_at=due, now=last + timedelta(seconds=300), runs=runs)
    assert r1 == []
    r2 = plan_escalations(escs, trigger_kind="sla_breach", breach_due_at=due, now=last + timedelta(seconds=600), runs=runs)
    assert len(r2) == 1 and r2[0].run_no == 2


def test_manual_ignores_after():
    escs = [_esc(1, 9999, kind="manual")]
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    r = plan_escalations(escs, trigger_kind="manual", breach_due_at=due, now=due, runs=[])
    assert len(r) == 1 and r[0].run_no == 1


def test_wrong_trigger_kind_skipped():
    escs = [_esc(1, 0, kind="sla_warn")]
    due = datetime(2026, 1, 1, tzinfo=timezone.utc)
    r = plan_escalations(escs, trigger_kind="sla_breach", breach_due_at=due, now=due, runs=[])
    assert r == []
