"""U26: cross-bundle inheritance resolution."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowforge_jtbd.dsl.resolver import ResolutionError, resolve_bundle


def _bundle(tmp_path: Path, name: str, *, jtbd_id: str, inherits: list[str] | None = None,
            roles: list[str] | None = None) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({
        "project": {
            "name": name, "package": name, "domain": "x", "version": "1.0.0",
            **({"inherits": inherits} if inherits else {}),
        },
        "shared": {"roles": roles or []},
        "jtbds": [{
            "id": jtbd_id, "jtbd_id": jtbd_id, "version": "1.0.0",
            "actor": {"role": "user"}, "situation": "s", "motivation": "m",
            "outcome": "o", "success_criteria": ["sc"],
        }],
    }))
    return path


def test_merge_and_provenance(tmp_path):
    parent = _bundle(tmp_path, "parent", jtbd_id="shared", roles=["reviewer"])
    child = _bundle(tmp_path, "child", jtbd_id="shared",
                    inherits=["parent@1.0.0:parent.json"], roles=["admin"])
    result = resolve_bundle(child)
    assert [spec["id"] for spec in result["jtbds"]] == ["shared"]
    assert result["jtbds"][0]["actor"]["role"] == "user"
    assert set(result["shared"]["roles"]) == {"reviewer", "admin"}
    assert result["inheritance"]["parents"] == ["parent@1.0.0:parent.json"]
    assert result["inheritance"]["hashes"]["parent@1.0.0:parent.json"].startswith("sha256:")


def test_child_precedence_and_new_spec(tmp_path):
    parent = _bundle(tmp_path, "parent", jtbd_id="shared")
    child = _bundle(tmp_path, "child", jtbd_id="extra",
                    inherits=["parent@1.0.0:parent.json"])
    result = resolve_bundle(child)
    assert [spec["id"] for spec in result["jtbds"]] == ["shared", "extra"]


def test_cycle_and_errors(tmp_path):
    a = _bundle(tmp_path, "a", jtbd_id="a", inherits=["a@1.0.0:a.json"])
    with pytest.raises(ResolutionError, match="inheritance cycle"):
        resolve_bundle(a)
    b = _bundle(tmp_path, "b", jtbd_id="b", inherits=["missing@1.0.0:nope.json"])
    with pytest.raises(ResolutionError, match="missing parent bundle"):
        resolve_bundle(b)


def test_yaml_parent_and_invalid_reference(tmp_path):
    parent = _bundle(tmp_path, "parent", jtbd_id="p")
    yaml_path = tmp_path / "parent.yaml"
    import yaml

    yaml_path.write_text(yaml.safe_load(parent.read_text()) and yaml.safe_dump(
        json.loads(parent.read_text())
    ))
    child = _bundle(tmp_path, "child", jtbd_id="c",
                    inherits=["parent@1.0.0:parent.yaml"])
    assert len(resolve_bundle(child)["jtbds"]) == 2
    bad = _bundle(tmp_path, "bad", jtbd_id="x", inherits=["BAD REF"])
    with pytest.raises(ResolutionError, match="invalid inheritance reference"):
        resolve_bundle(bad)


def test_resolver_helpers_and_schema_validation(tmp_path):
    from pydantic import ValidationError

    from flowforge_jtbd.dsl.resolver import _load
    from flowforge_jtbd.dsl.spec import JtbdProject

    with pytest.raises(ResolutionError, match="missing parent bundle"):
        _load(tmp_path / "missing.json")
    with pytest.raises(ValidationError, match="invalid inheritance reference"):
        JtbdProject(name="bad", package="bad", domain="x", inherits=["BAD"])

    parent = _bundle(tmp_path, "parent", jtbd_id="p", roles=["reviewer"])
    child = _bundle(tmp_path, "child", jtbd_id="c",
                    inherits=["parent@1.0.0:parent.json"], roles=["reviewer"])
    assert resolve_bundle(child)["shared"]["roles"] == ["reviewer"]


def test_valid_inheritance_reference_on_project():
    from flowforge_jtbd.dsl.spec import JtbdProject

    project = JtbdProject(
        name="ok", package="ok", domain="x",
        inherits=["parent@1.0.0:parent.json", "other@2.1.0:other.yaml"],
    )
    assert len(project.inherits) == 2
