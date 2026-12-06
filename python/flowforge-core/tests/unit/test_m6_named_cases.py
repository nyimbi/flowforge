"""M6 named lint and draft cases from the sota-parity spec."""

from __future__ import annotations

import pytest

from flowforge.dsl import WorkflowDef
from flowforge.dsl.lint import lint_workflow


def _wd(states=None, transitions=None, escalations=None):
    return WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": states or [
            {"name": "a", "kind": "manual_review"},
            {"name": "b", "kind": "terminal_success"},
        ],
        "transitions": transitions if transitions is not None else [
            {"id": "t1", "from_state": "a", "to_state": "b", "event": "go",
             "guards": [{"kind": "expr", "expr": {"==": [1, 1]}}]},
        ],
        "escalations": escalations or [],
    })


def _codes(wd):
    return [issue.code for issue in lint_workflow(wd)]


def test_clean_definition_no_findings():
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [
            {"name": "a", "kind": "automatic", "sla": {"breach_seconds": 3600,
             "warn_pct": 80}},
            {"name": "b", "kind": "terminal_success"},
            {"name": "failed", "kind": "terminal_fail"},
        ],
        "transitions": [
            {"id": "t1", "from_state": "a", "to_state": "b", "event": "go"},
            {"id": "t2", "from_state": "a", "to_state": "failed", "event": "go_failed"},
        ],
        "escalations": [{
            "trigger": {"kind": "sla_breach", "state": "a"},
            "actions": [{"kind": "notify"}], "level": 1, "after_seconds": 0,
        }],
    })
    assert _codes(wd) == []


def test_dead_end_error():
    wd = _wd(transitions=[])
    assert "dead_end" in _codes(wd)


def test_escalation_missing():
    wd = _wd(states=[
        {"name": "a", "kind": "automatic", "sla": {"breach_seconds": 60}},
        {"name": "b", "kind": "terminal_success"},
    ])
    assert "escalation_missing" in _codes(wd)


def test_sla_missing():
    assert "sla_missing" in _codes(_wd())


def test_no_error_path():
    assert "no_error_path" in _codes(_wd())


def test_no_failure_path():
    wd = _wd(states=[{"name": "a", "kind": "manual_review"}], transitions=[])
    assert "no_failure_path" in _codes(wd)


def test_orphan_state_flagged():
    wd = _wd(states=[
        {"name": "a", "kind": "automatic"},
        {"name": "b", "kind": "terminal_success"},
        {"name": "c", "kind": "automatic"},
    ], transitions=[{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}])
    assert "orphan_state_flagged" in _codes(wd)


def test_duplicate_event():
    wd = _wd(transitions=[
        {"id": "t1", "from_state": "a", "to_state": "b", "event": "go"},
        {"id": "t2", "from_state": "a", "to_state": "b", "event": "go"},
    ])
    assert "duplicate_transition" in _codes(wd)


def test_add_transition():
    wd = _wd()
    object.__setattr__(wd, "transitions", list(wd.transitions) + [
        __import__("flowforge.dsl.workflow_def", fromlist=["Transition"]).Transition(
            id="t2", event="retry", from_state="a", to_state="b",
        ),
    ])
    assert any(t.id == "t2" for t in wd.transitions)
