from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl.workflow_def import State, Trigger, WorkflowDef
from flowforge.compiler.validator import validate
from flowforge.engine.stuck import find_stuck
from datetime import datetime, timezone


def test_state_mapping_bad_input_path():
    with pytest.raises(ValidationError, match="invalid mapping path"):
        State.model_validate({"name": "a", "kind": "subworkflow", "subworkflow_key": "sub", "subworkflow_input": {"x": "bad"}})


def test_state_mapping_bad_output_key():
    with pytest.raises(ValidationError, match="invalid mapping path"):
        State.model_validate({"name": "a", "kind": "subworkflow", "subworkflow_key": "sub", "subworkflow_output": {"bad-key": "context.x"}})


def test_state_mapping_bad_output_path():
    with pytest.raises(ValidationError, match="invalid mapping path"):
        State.model_validate({"name": "a", "kind": "subworkflow", "subworkflow_key": "sub", "subworkflow_output": {"x": "bad"}})


def test_state_mapping_on_non_subworkflow():
    with pytest.raises(ValidationError, match="non-subworkflow"):
        State.model_validate({"name": "a", "kind": "manual_review", "subworkflow_input": {"x": "context.y"}})


def test_state_subworkflow_without_key():
    with pytest.raises(ValidationError, match="subworkflow_key required"):
        State.model_validate({"name": "a", "kind": "subworkflow"})


def test_trigger_cron_bad_field_count():
    with pytest.raises(ValidationError, match="cron trigger needs expr only"):
        Trigger.model_validate({"id": "x", "kind": "cron", "expr": "0 2"})


def test_trigger_interval_bad():
    with pytest.raises(ValidationError):
        Trigger.model_validate({"id": "x", "kind": "interval", "expr": "0 2 * * *"})


def test_trigger_once_bad():
    with pytest.raises(ValidationError):
        Trigger.model_validate({"id": "x", "kind": "once", "every_seconds": 60})


def test_validator_subworkflow_requires_key():
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "subworkflow", "subworkflow_key": "sub"}],
    })
    # pass a state without subworkflow_key by model_construct to exercise validator
    bad = State.model_construct(name="b", kind="subworkflow", subworkflow_key=None)
    wd2 = WorkflowDef.model_construct(
        key="t", version="1", subject_kind="s", initial_state="b",
        states=[bad], transitions=[], escalations=[], triggers=[],
    )
    rep = validate(wd2)
    assert any("requires subworkflow_key" in e for e in rep.errors)


def test_stuck_skips_missing_entered_at():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert find_stuck([object()], now=now) == []
