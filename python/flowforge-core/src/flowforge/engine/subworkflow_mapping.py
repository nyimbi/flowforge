"""Pure sub-workflow input/output mapping (M3, U3-2)."""

from __future__ import annotations

from typing import Any


def _get(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = getattr(cur, part, None)
    return cur


def _set(obj: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    cur = obj
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value


def apply_input_mapping(mapping: dict[str, str], parent_context: dict[str, Any]) -> dict[str, Any]:
    """Resolve input mapping: keys become child context paths, values are parent context paths."""
    out: dict[str, Any] = {}
    for child_key, parent_path in (mapping or {}).items():
        # parent_path like "context.foo"
        src = parent_path
        if src.startswith("context."):
            src = src[len("context."):]
        val = _get(parent_context, src) if src else parent_context
        # child_key like "context.bar" or "bar"
        dst = child_key
        if dst.startswith("context."):
            dst = dst[len("context."):]
        _set(out, dst, val)
    return out


def apply_output_mapping(mapping: dict[str, str], child_context: dict[str, Any], parent_context: dict[str, Any]) -> dict[str, Any]:
    """Apply output mapping: keys are parent targets, values are child source paths."""
    out = dict(parent_context)
    for parent_key, child_path in (mapping or {}).items():
        src = child_path
        if src.startswith("context."):
            src = src[len("context."):]
        val = _get(child_context, src)
        dst = parent_key
        if dst.startswith("context."):
            dst = dst[len("context."):]
        _set(out, dst, val)
    return out
