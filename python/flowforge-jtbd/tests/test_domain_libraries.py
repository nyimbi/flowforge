"""CI gate: shipped domain libraries stay on the canonical spec.

The domain packages are baseline workflows, not prose fixtures. Every
descriptor and example bundle must validate against the canonical models,
every bundle must satisfy the generated JSON schema, and the forward
migration must be idempotent so regeneration cannot drift.
"""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

import jsonschema
import pytest
import yaml

from flowforge_jtbd.dsl.migrate import migrate_bundle, migrate_jtbd
from flowforge_jtbd.dsl.spec import JtbdBundle, JtbdSpec

ROOT = Path(__file__).resolve().parents[3]
DESCRIPTORS = sorted(ROOT.glob("python/flowforge-jtbd-*/src/*/jtbds/*.yaml"))
BUNDLES = sorted(ROOT.glob("python/flowforge-jtbd-*/src/*/examples/bundle.json"))
MANIFESTS = sorted(ROOT.glob("python/flowforge-jtbd-*/src/*/examples/bundle.yaml"))


def test_libraries_are_present() -> None:
    assert len(DESCRIPTORS) >= 150
    assert len(BUNDLES) >= 30
    assert len(MANIFESTS) == len(BUNDLES)


@pytest.mark.parametrize("path", DESCRIPTORS, ids=lambda p: p.parent.parent.parent.name + "/" + p.name)
def test_descriptor_is_canonical(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    JtbdSpec.model_validate(raw)


@pytest.mark.parametrize("path", BUNDLES, ids=lambda p: p.parent.parent.parent.name)
def test_bundle_is_canonical(path: Path) -> None:
    JtbdBundle.model_validate(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("path", MANIFESTS, ids=lambda p: p.parent.parent.parent.name)
def test_yaml_manifest_is_canonical(path: Path) -> None:
    JtbdBundle.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("path", BUNDLES, ids=lambda p: p.parent.parent.parent.name)
def test_bundle_satisfies_json_schema(path: Path) -> None:
    schema = json.loads(
        files("flowforge.dsl.schema").joinpath("jtbd-1.0.schema.json").read_text()
    )
    jsonschema.Draft202012Validator(schema).validate(
        json.loads(path.read_text(encoding="utf-8"))
    )


@pytest.mark.parametrize("path", DESCRIPTORS[:5], ids=lambda p: p.name)
def test_descriptor_migration_is_idempotent(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert migrate_jtbd(raw) == raw


@pytest.mark.parametrize("path", BUNDLES[:5], ids=lambda p: p.parent.parent.parent.name)
def test_bundle_migration_is_idempotent(path: Path) -> None:
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert migrate_bundle(raw) == raw
