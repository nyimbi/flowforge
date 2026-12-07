"""U10: remote connector manifests and tenant enablement catalog rules."""

from __future__ import annotations

import json

import pytest

from flowforge_connectors.registry import ConnectorRegistry, ManifestError


def _write(tmp_path, payload):
    path = tmp_path / "manifests.json"
    path.write_text(json.dumps(payload))
    return path


def test_remote_manifest_and_filters(tmp_path):
    path = _write(tmp_path, [{
        "id": "custom", "name": "Custom", "category": "integration",
        "capabilities": ["request"], "credentials": ["token"],
        "health_check": "/health", "version": "2.1.0",
        "enabled_by_default": False,
    }])
    registry = ConnectorRegistry.load(path)
    assert registry.get("custom") is not None
    assert registry.get("custom").as_dict()["source"] == "remote"
    assert "custom" not in [m.id for m in registry.list()]
    assert "custom" in [m.id for m in registry.list(include_disabled=True)]
    assert [m.id for m in registry.list(category="event_bus")] == ["kafka", "sqs"]
    assert [m.id for m in registry.find("trigger")] == ["kafka", "sqs"]
    assert registry.get("missing") is None


def test_remote_manifest_errors(tmp_path):
    with pytest.raises(ManifestError, match="JSON array"):
        ConnectorRegistry.load(_write(tmp_path, {}))
    with pytest.raises(ManifestError, match="must be an object"):
        ConnectorRegistry.load(_write(tmp_path, ["oops"]))
    with pytest.raises(ManifestError, match="invalid manifest entry"):
        ConnectorRegistry.load(_write(tmp_path, [{"id": "x", "bogus": 1}]))
    with pytest.raises(ManifestError, match="duplicate connector id: http"):
        ConnectorRegistry.load(_write(tmp_path, [{
            "id": "http", "name": "dup", "category": "x", "capabilities": [],
        }]))
    assert len(ConnectorRegistry.load().list()) == 8
