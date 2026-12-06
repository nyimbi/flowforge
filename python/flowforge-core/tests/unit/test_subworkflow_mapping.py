from __future__ import annotations

from flowforge.engine.subworkflow_mapping import apply_input_mapping, apply_output_mapping


def test_input_mapping():
    parent = {"context": {"foo": 42}}
    m = {"context.bar": "context.foo"}
    out = apply_input_mapping(m, parent)
    assert (out.get("context") or out).get("bar") == 42


def test_output_mapping():
    parent = {"context": {}}
    child = {"context": {"result": 7}}
    m = {"context.total": "context.result"}
    out = apply_output_mapping(m, child, parent)
    assert (out.get("context") or {}).get("total") == 7


def test_input_mapping_unprefixed():
    from flowforge.engine.subworkflow_mapping import apply_input_mapping
    out = apply_input_mapping({"bar": "foo"}, {"foo": 7})
    assert out["bar"] == 7


def test_input_mapping_nested():
    from flowforge.engine.subworkflow_mapping import apply_input_mapping
    out = apply_input_mapping({"a.b": "foo.bar"}, {"foo": {"bar": 9}})
    assert out["a"]["b"] == 9


def test_input_mapping_missing():
    from flowforge.engine.subworkflow_mapping import apply_input_mapping
    out = apply_input_mapping({"bar": "missing"}, {"foo": 7})
    assert "bar" in out
    assert out["bar"] is None


def test_output_mapping_unprefixed():
    from flowforge.engine.subworkflow_mapping import apply_output_mapping
    out = apply_output_mapping({"total": "result"}, {"result": 5}, {})
    assert out["total"] == 5


def test_output_mapping_nested():
    from flowforge.engine.subworkflow_mapping import apply_output_mapping
    out = apply_output_mapping({"a.b": "c.d"}, {"c": {"d": 3}}, {"keep": 1})
    assert out["a"]["b"] == 3
    assert out["keep"] == 1


def test_output_mapping_missing():
    from flowforge.engine.subworkflow_mapping import apply_output_mapping
    out = apply_output_mapping({"total": "missing"}, {}, {})
    assert out["total"] is None


def test_resolves_nested():
    from flowforge.engine.subworkflow_mapping import resolve_path

    assert resolve_path({"context": {"a": {"b": 3}}}, "context.a.b") == 3


def test_missing_segment():
    import pytest
    from flowforge.engine.subworkflow_mapping import MappingError, resolve_path

    with pytest.raises(MappingError, match="missing path: context.a.zz"):
        resolve_path({"context": {"a": {"b": 3}}}, "context.a.zz")


def test_unprefixed_path_rejected():
    import pytest
    from flowforge.engine.subworkflow_mapping import MappingError, resolve_path

    with pytest.raises(MappingError, match="missing path"):
        resolve_path({"a": 1}, "a")


def test_input_copies_values():
    from flowforge.engine.subworkflow_mapping import apply_input

    parent = {"claim": {"amount": 500}}
    assert apply_input(parent, {"amount": "context.claim.amount"}) == {"amount": 500}


def test_output_writes_back():
    from flowforge.engine.subworkflow_mapping import apply_output

    child = {"result": {"amount": 450}}
    assert apply_output(child, {"approved": "context.result.amount"}) == {"approved": 450}


def test_values_are_copied_not_shared():
    import copy
    from flowforge.engine.subworkflow_mapping import apply_input

    parent = {"claim": {"amount": 500}}
    out = apply_input(parent, {"amount": "context.claim.amount"})
    out["amount"] = 0
    assert parent == {"claim": {"amount": 500}}
    assert copy.deepcopy(parent) == parent
