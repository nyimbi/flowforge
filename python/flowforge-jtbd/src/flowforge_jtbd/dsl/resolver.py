"""Cross-bundle inheritance resolution (U26)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

REFERENCE = re.compile(r"^([a-z][a-z0-9_]*)@(\d+\.\d+\.\d+):(.+)$")


class ResolutionError(ValueError):
    """Raised when inheritance cannot be resolved."""


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ResolutionError(f"missing parent bundle: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    import yaml

    return yaml.safe_load(text)


def _hash(document: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def resolve_bundle(path: Path, *, roots: list[Path] | None = None) -> dict[str, Any]:
    """Resolve ``project.inherits`` recursively and merge by id."""
    roots = roots or [path.parent]
    stack: list[Path] = []
    return _resolve(path, roots, stack)


def _resolve(path: Path, roots: list[Path], stack: list[Path]) -> dict[str, Any]:
    resolved_path = path.resolve()
    if resolved_path in stack:
        chain = " -> ".join(str(item) for item in stack + [resolved_path])
        raise ResolutionError(f"inheritance cycle: {chain}")
    stack.append(resolved_path)
    document = _load(resolved_path)
    project = document.get("project") or {}
    parents = list(project.get("inherits") or [])
    merged: dict[str, Any] | None = None
    for reference in parents:
        match = REFERENCE.match(reference)
        if not match:
            raise ResolutionError(f"invalid inheritance reference: {reference}")
        _, _, relative = match.groups()
        parent_path = next(
            (root / relative for root in roots if (root / relative).is_file()),
            None,
        )
        if parent_path is None:
            raise ResolutionError(f"missing parent bundle: {relative}")
        parent = _resolve(parent_path, roots, stack)
        merged = _merge(parent, merged) if merged is not None else parent
    result = _merge(merged, document) if merged is not None else dict(document)
    provenance = result.setdefault("inheritance", {"parents": [], "hashes": {}})
    for reference in parents:
        match = REFERENCE.match(reference)
        assert match is not None
        relative = match.group(3)
        parent_path = next(root / relative for root in roots if (root / relative).is_file())
        provenance["parents"].append(reference)
        provenance["hashes"][reference] = _hash(_load(parent_path))
    stack.pop()
    return result


def _merge(base: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    merged = json.loads(json.dumps(base))
    merged.update(json.loads(json.dumps(child)))
    shared = dict(base.get("shared") or {})
    child_shared = dict(child.get("shared") or {})
    for key in ("roles", "permissions", "entities"):
        combined = list(shared.get(key) or [])
        for item in child_shared.get(key) or []:
            if item not in combined:
                combined.append(item)
        shared[key] = combined
    merged["shared"] = shared

    specs = list(base.get("jtbds") or [])
    for incoming in child.get("jtbds") or []:
        index = next(
            (i for i, spec in enumerate(specs) if spec.get("id") == incoming.get("id")),
            None,
        )
        if index is None:
            specs.append(incoming)
        else:
            specs[index] = {**specs[index], **incoming}
    merged["jtbds"] = specs
    return merged
