"""Connector marketplace catalog (iPaaS discovery surface).

A manifest is static, auditable metadata: what a connector does, its
category and required credentials. The registry is read-only; hosts decide
which connectors are enabled for a tenant.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConnectorManifest:
    id: str
    name: str
    category: str
    capabilities: tuple[str, ...]
    credentials: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id, "name": self.name, "category": self.category,
            "capabilities": list(self.capabilities),
            "credentials": list(self.credentials),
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
    """Search the built-in catalog by category, capability or identifier."""

    def __init__(self, manifests: tuple[ConnectorManifest, ...] = BUILTIN_MANIFESTS) -> None:
        self._manifests = manifests

    def list(self, *, category: str | None = None) -> list[ConnectorManifest]:
        if category is None:
            return list(self._manifests)
        return [m for m in self._manifests if m.category == category]

    def find(self, capability: str) -> list[ConnectorManifest]:
        return [m for m in self._manifests if capability in m.capabilities]

    def get(self, connector_id: str) -> ConnectorManifest | None:
        return next((m for m in self._manifests if m.id == connector_id), None)
