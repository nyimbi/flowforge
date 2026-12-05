import pytest
from flowforge.dmn import evaluate_dmn, DmnTable

def test_dmn_ne_and_error():
    t = DmnTable.model_validate({"id":"t","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"ne","value":1}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t, {"x":2}) in ({"ok":True}, [{"ok":True}])
    # exception path: compare None < 5? or incompatible
    t2 = DmnTable.model_validate({"id":"t2","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"lt","value":5}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t2, {"x": None}) in ({}, [])
