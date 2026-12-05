import pytest
from flowforge.replay.fault import FaultInjector, FaultSpec, FaultMode
from flowforge.dmn import evaluate_dmn, DmnTable
from flowforge.compiler.validator import validate
from flowforge.dsl import WorkflowDef

def test_fault_should_inject_transition_mismatch():
    spec = FaultSpec(mode=FaultMode.gate_fail, target_state="a", target_transition_id="t2")
    inj = FaultInjector([spec])
    assert inj.should_inject("a", transition_id="t1") is None
    assert inj.should_inject("a", transition_id="t2") is spec

def test_dmn_more_branches():
    t = DmnTable.model_validate({"id":"t","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"not_in","value":[1,2]}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t, {"x":3}) in ({"ok":True}, [{"ok":True}])
    t2 = DmnTable.model_validate({"id":"t2","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"contains","value":"a"}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t2, {"x":"cab"}) in ({"ok":True}, [{"ok":True}])
    # type error path
    t3 = DmnTable.model_validate({"id":"t3","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"gt","value":1}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t3, {"x":"nope"}) in ({}, [])

def test_validator_effect_expr_arity():
    wd = WorkflowDef.model_validate({
        "key":"v","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","effects":[{"kind":"create_entity","entity":"x","expr":{"badop":[1]},"values":{"name":{"and":[]}}}]}],
    })
    r = validate(wd)
    assert not r.ok
