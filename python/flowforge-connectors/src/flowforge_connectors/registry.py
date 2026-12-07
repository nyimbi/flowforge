"""Connector marketplace catalog with validated remote manifests (U10).

A manifest is auditable metadata: what a connector does, its category and
required credentials. Enablement is per tenant and lives in the host store;
the catalog itself never grants access.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


class ManifestError(ValueError):
    """Raised when a remote manifest file is invalid or ambiguous."""


@dataclass(frozen=True)
class ConnectorManifest:
    id: str
    name: str
    category: str
    capabilities: tuple[str, ...]
    credentials: tuple[str, ...] = ()
    source: Literal["builtin", "remote"] = "builtin"
    health_check: str | None = None
    version: str = "1.0.0"
    enabled_by_default: bool = True

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id, "name": self.name, "category": self.category,
            "capabilities": list(self.capabilities),
            "credentials": list(self.credentials),
            "source": self.source, "health_check": self.health_check,
            "version": self.version, "enabled_by_default": self.enabled_by_default,
        }


BUILTIN_MANIFESTS: tuple[ConnectorManifest, ...] = (
    ConnectorManifest("http", "HTTP", "integration", ("request", "webhook")),
    ConnectorManifest("kafka", "Kafka", "event_bus", ("trigger",), ("bootstrap_servers",)),
    ConnectorManifest("sqs", "Amazon SQS", "event_bus", ("trigger",), ("queue_url", "region")),
    ConnectorManifest("ocr", "OCR", "document", ("extract_text",)),
    ConnectorManifest("rpa", "RPA", "automation", ("click", "fill", "press")),
    ConnectorManifest("s3", "Amazon S3", "document", ("store", "retrieve")),
    ConnectorManifest("postgres", "PostgreSQL", "database", ("query",)),
    ConnectorManifest("redis", "Redis", "cache", ("get", "set")),
)


class ConnectorRegistry:
    """Search built-in and remote manifests by category, capability or id."""

    def __init__(self, manifests: tuple[ConnectorManifest, ...] = BUILTIN_MANIFESTS) -> None:
        self._manifests = manifests

    @classmethod
    def load(cls, remote_path: Path | None = None) -> "ConnectorRegistry":
        """Read remote manifests after the built-ins and refuse duplicate ids."""
        path = remote_path or os.environ.get("FLOWFORGE_CONNECTOR_MANIFESTS")
        manifests = list(BUILTIN_MANIFESTS)
        if path:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ManifestError("manifest file must contain a JSON array")
            for entry in raw:
                if not isinstance(entry, dict):
                    raise ManifestError("manifest entry must be an object")
                try:
                    manifest = ConnectorManifest(
                        **entry, source="remote",
                    )
                except TypeError as exc:
                    raise ManifestError(f"invalid manifest entry: {exc}") from exc
                manifests.append(manifest)
        ids = [m.id for m in manifests]
        duplicates = {item for item in ids if ids.count(item) > 1}
        if duplicates:
            raise ManifestError("duplicate connector id: " + ",".join(sorted(duplicates)))
        return cls(tuple(manifests))

    def list(
        self,
        *,
        category: str | None = None,
        include_disabled: bool = False,
    ) -> list[ConnectorManifest]:
        items = [
            m for m in self._manifests
            if (include_disabled or m.enabled_by_default)
            and (category is None or m.category == category)
        ]
        return items

    def find(self, capability: str) -> list[ConnectorManifest]:
        return [m for m in self._manifests if capability in m.capabilities]

    def get(self, connector_id: str) -> ConnectorManifest | None:
        return next((m for m in self._manifests if m.id == connector_id), None)
