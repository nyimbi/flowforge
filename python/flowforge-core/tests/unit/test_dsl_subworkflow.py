"""U3-1: subworkflow DSL fields and validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowforge.dsl import WorkflowDef


def _wd(state: dict):
    return {
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "start",
        "states": [{"name": "start", "kind": "automatic"}, state],
        "transitions": [],
    }


def _sub(**extra):
    return {"name": "child", "kind": "subworkflow", "subworkflow_key": "c", **extra}


def test_valid_mapping_loads():
    wd = WorkflowDef.model_validate(_wd(_sub(
        subworkflow_input={"amount": "context.claim.amount"},
        subworkflow_output={"approved": "context.result.amount"},
    )))
    state = wd.states[1]
    assert state.subworkflow_input == {"amount": "context.claim.amount"}
    assert state.subworkflow_output == {"approved": "context.result.amount"}


def test_bad_path_rejected():
    with pytest.raises(ValidationError, match="invalid mapping path"):
        WorkflowDef.model_validate(_wd(_sub(subworkflow_input={"x": "claim.amount"})))


def test_mapping_on_task_rejected():
    with pytest.raises(ValidationError, match="non-subworkflow state"):
        WorkflowDef.model_validate(_wd({
            "name": "task", "kind": "manual_review",
            "subworkflow_input": {"x": "context.x"},
        }))


def test_subworkflow_needs_key():
    with pytest.raises(ValidationError, match="subworkflow_key required"):
        WorkflowDef.model_validate(_wd({"name": "child", "kind": "subworkflow"}))


def test_close_default():
    wd = WorkflowDef.model_validate(_wd(_sub()))
    assert wd.states[1].subworkflow_close == "request_cancel"
    assert wd.states[1].subworkflow_timeout_seconds is None
