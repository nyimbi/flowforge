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
