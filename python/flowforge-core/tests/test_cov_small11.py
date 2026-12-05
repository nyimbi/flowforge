import pytest
from flowforge.compiler.validator import validate
from flowforge.dsl import WorkflowDef

def test_validator_rejects_hibernate_effect():
    wd = WorkflowDef.model_validate({
        "key":"v","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"http_call","url":"http://x"}]}],
    })
    # manually inject hibernate effect to bypass model if needed
    wd.transitions[0].effects[0].kind = "hibernate"  # type: ignore[assignment]
    r = validate(wd)
    assert not r.ok
    assert any("hibernate" in e for e in r.errors)

def test_validator_gate_missing_permission_and_expr():
    wd = WorkflowDef.model_validate({
        "key":"v2","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","gates":[{"kind":"permission"}]}],
    })
    r = validate(wd)
    assert not r.ok
    wd2 = WorkflowDef.model_validate({
        "key":"v3","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","gates":[{"kind":"expr"}]}],
    })
    r2 = validate(wd2)
    assert not r2.ok
