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


class MappingError(ValueError):
    """A mapped context path could not be resolved."""


def resolve_path(root: dict[str, Any], dotted: str) -> Any:
    """Resolve a ``context.``-prefixed dotted path against *root*.

    The first segment is dropped; remaining segments walk nested dicts.
    Raises :class:`MappingError` when a segment is absent.
    """
    parts = dotted.split(".")
    if not parts or parts[0] != "context":
        raise MappingError(f"missing path: {dotted}")
    # Callers may pass either a wrapped root ({"context": ...}) or a plain
    # context dict; keep one resolver for both.
    segments = parts if isinstance(root, dict) and "context" in root else parts[1:]
    cursor: Any = root
    for part in segments:
        if not isinstance(cursor, dict) or part not in cursor:
            raise MappingError(f"missing path: {dotted}")
        cursor = cursor[part]
    return cursor


def apply_input(parent_context: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """Copy mapped parent values into a fresh child context."""
    import copy

    wrapped = {"context": parent_context}
    return {
        key: copy.deepcopy(resolve_path(wrapped, path))
        for key, path in (mapping or {}).items()
    }


def apply_output(child_context: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """Return parent-bound values copied from the child context."""
    import copy

    wrapped = {"context": child_context}
    return {
        key: copy.deepcopy(resolve_path(wrapped, path))
        for key, path in (mapping or {}).items()
    }
