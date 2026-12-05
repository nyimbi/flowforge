from __future__ import annotations

from flowforge.dsl import WorkflowDef
from flowforge.dsl.lint import lint_workflow


def test_lint_dead_end_state33():
    wd = WorkflowDef.model_validate({
        "key": "t", "version": "1", "subject_kind": "s", "initial_state": "a",
        "states": [{"name": "a", "kind": "manual_review"}, {"name": "b", "kind": "manual_review"}],
        "transitions": [{"id": "t1", "from_state": "a", "to_state": "b", "event": "go"}],
    })
    issues = lint_workflow(wd)
    codes = [i.code for i in issues]
    assert "dead_end" in codes
