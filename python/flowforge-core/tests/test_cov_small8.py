import pytest
from flowforge.dmn import evaluate_dmn, DmnTable
from flowforge.compiler.validator import validate
from flowforge.dsl import WorkflowDef

def test_dmn_more_ops():
    t = DmnTable.model_validate({"id":"t","hit_policy":"ANY","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"not_contains","value":"z"}],"outputs":{"y":1}},
    ]})
    assert evaluate_dmn(t, {"x":"abc"}) == [{"y":1}]
    t2 = DmnTable.model_validate({"id":"t2","hit_policy":"ANY","rules":[
        {"id":"r1","conditions":[{"field":"s","op":"ends_with","value":"lo"}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t2, {"s":"hello"}) == [{"ok":True}]
    t3 = DmnTable.model_validate({"id":"t3","hit_policy":"ANY","rules":[
        {"id":"r1","conditions":[{"field":"n","op":"between","value":[1,10]}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t3, {"n":5}) == [{"ok":True}]
    # no match ANY
    t4 = DmnTable.model_validate({"id":"t4","hit_policy":"ANY","rules":[
        {"id":"r1","conditions":[{"field":"n","op":"eq","value":1}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t4, {"n":2}) == []

def test_validator_hibernate_effect():
    wd = WorkflowDef.model_validate({
        "key":"v","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"http_call","url":"http://x"}]}],
    })
    r = validate(wd)
    assert r.ok
