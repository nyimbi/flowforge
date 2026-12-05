"""Pure sub-workflow input/output mapping (M3, U3-2)."""

from __future__ import annotations

from typing import Any


def _get(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            if part in cur:
                cur = cur.get(part)
            elif "context" in cur and isinstance(cur["context"], dict) and part in cur["context"]:
                cur = cur["context"].get(part)
            else:
                cur = None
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
    out: dict[str, Any] = {}
    if isinstance(parent_context, dict) and "context" in parent_context:
        out["context"] = {}
    for child_key, parent_path in (mapping or {}).items():
        src = parent_path
        if src.startswith("context."):
            src = src[len("context."):]
        val = _get(parent_context, src)
        dst = child_key
        if dst.startswith("context."):
            dst = dst[len("context."):]
            if "context" not in out:
                out["context"] = {}
            _set(out["context"], dst, val)
        else:
            _set(out, dst, val)
    return out


def apply_output_mapping(mapping: dict[str, str], child_context: dict[str, Any], parent_context: dict[str, Any]) -> dict[str, Any]:
    out = dict(parent_context)
    if isinstance(parent_context, dict) and "context" not in out:
        out["context"] = {}
    for parent_key, child_path in (mapping or {}).items():
        src = child_path
        if src.startswith("context."):
            src = src[len("context."):]
        val = _get(child_context, src)
        dst = parent_key
        if dst.startswith("context."):
            dst = dst[len("context."):]
            _set(out["context"], dst, val)
        else:
            _set(out, dst, val)
    return out
