from flowforge.dmn import evaluate_dmn, DmnTable

def test_dmn_le():
    t = DmnTable.model_validate({"id":"t","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"x","op":"le","value":5}],"outputs":{"ok":True}},
    ]})
    assert evaluate_dmn(t, {"x":5}) in ({"ok":True}, [{"ok":True}])
