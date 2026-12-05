from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl.workflow_def import Sla, Trigger, WorkflowDef, Escalation, EscalationAction, EscalationTrigger


def test_cron_trigger_loads():
    t = Trigger.model_validate({"id": "nightly", "kind": "cron", "expr": "0 2 * * *", "timezone": "Europe/Berlin"})
    assert t.misfire == "fire_once"


def test_cron_with_every_rejected():
    with pytest.raises(ValidationError) as e:
        Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "every_seconds": 3600})
    assert "cron trigger needs expr only" in str(e.value)


def test_interval_below_minimum():
    with pytest.raises(ValidationError):
        Trigger.model_validate({"id": "x", "kind": "interval", "every_seconds": 59})


def test_once_naive_rejected():
    with pytest.raises(ValidationError):
        Trigger.model_validate({"id": "x", "kind": "once", "at": "2026-01-01T00:00:00"})


def test_bad_zone_rejected():
    with pytest.raises(ValidationError) as e:
        Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2 * * *", "timezone": "Mars/Olympus"})
    assert "unknown timezone" in str(e.value)


def test_duplicate_trigger_id():
    with pytest.raises(ValidationError) as e:
        WorkflowDef.model_validate({
            "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
            "states": [{"name": "a", "kind": "manual_review"}],
            "triggers": [
                {"id": "a", "kind": "cron", "expr": "0 2 * * *"},
                {"id": "a", "kind": "cron", "expr": "0 3 * * *"},
            ],
        })
    assert "duplicate trigger id: a" in str(e.value)


def test_business_needs_calendar():
    with pytest.raises(ValidationError) as e:
        Sla(clock="business")
    assert "business clock needs calendar_key" in str(e.value)


def test_escalation_action_closed():
    with pytest.raises(ValidationError):
        EscalationAction(kind="raise_priority")


def test_duplicate_escalation_level():
    with pytest.raises(ValidationError) as e:
        WorkflowDef.model_validate({
            "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
            "states": [{"name": "a", "kind": "manual_review"}],
            "escalations": [
                {"trigger": {"kind": "sla_breach", "state": "a"}, "level": 1},
                {"trigger": {"kind": "sla_breach", "state": "a"}, "level": 1},
            ],
        })
    assert "duplicate escalation level 1 on state a" in str(e.value)
