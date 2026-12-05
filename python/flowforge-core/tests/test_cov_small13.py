import pytest
from flowforge.dsl import WorkflowDef, State
from flowforge.engine.dynamic_fork import _resolve_path, begin_fork, clear_fork, collect_fork_results
from flowforge.dmn import evaluate_dmn, DmnTable
from flowforge.dmn.evaluator import DmnEvaluationError
from flowforge.compiler.validator import validate

def test_resolve_path_error():
    assert _resolve_path({"a": 1}, "a.b") is None

def test_begin_fork_none_items():
    st = State.model_validate({"name":"p","kind":"parallel_map","fork_items_expr":"missing"})
    f = begin_fork({"other": 1}, st, fork_id="f1")
    assert len(f.branches) == 0

def test_clear_fork_noop():
    ctx = {}
    clear_fork(ctx)
    assert collect_fork_results(ctx) == []

def test_dmn_unknown_hit_policy_and_compare_error():
    # compare error returns False (TypeError)
    t = DmnTable.model_validate({"id":"t","hit_policy":"FIRST","rules":[
        {"id":"r1","conditions":[{"field":"n","op":"lt","value":10}],"outputs":{"ok":True}},
    ]})
    # comparing str < int triggers TypeError -> returns False
    assert evaluate_dmn(t, {"n":"nope"}) in ({}, [])
    # unknown hit policy via direct mutation
    t2 = DmnTable.model_validate({"id":"t2","hit_policy":"FIRST","rules":[]})
    t2.hit_policy = "BOGUS"  # type: ignore[assignment]
    with pytest.raises(DmnEvaluationError):
        evaluate_dmn(t2, {})

def test_validator_lookup_permission_warns():
    # covers validator branches around expr checks
    wd = WorkflowDef.model_validate({
        "key":"v","version":"1","subject_kind":"s","initial_state":"a",
        "states":[{"name":"a","kind":"manual_review"},{"name":"b","kind":"terminal_success"}],
        "transitions":[{"id":"t1","from_state":"a","to_state":"b","event":"go","guards":[{"kind":"expr","expr":{"==":[1,1]}}],"effects":[{"kind":"http_call","url":"http://x"}]}],
    })
    r = validate(wd)
    assert r.ok
