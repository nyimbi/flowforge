import pytest
from flowforge.dmn import evaluate_dmn, DmnTable
from flowforge.dmn.evaluator import DmnEvaluationError
from flowforge.replay.fault import FaultInjector, FaultSpec, FaultMode

def test_dmn_ge_and_unknown():
    t = DmnTable.model_validate({"id":"t","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"ge","value":5}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t, {"x":5}) in ({"ok":True}, [{"ok":True}])
    # unknown operator via mutation
    t2 = DmnTable.model_validate({"id":"t2","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"eq","value":1}],"outputs":{"ok":True}},
    ]})
    t2.rules[0].conditions[0].op = "bogus"  # type: ignore[assignment]
    with pytest.raises(DmnEvaluationError):
        evaluate_dmn(t2, {"x":1})

def test_fault_branch():
    inj = FaultInjector([])
    # mode with extras path already covered; cover should_inject no match
    spec = FaultSpec(mode=FaultMode.sla_breach, target_state="x")
    inj.register(spec)
    assert inj.should_inject("y") is None
