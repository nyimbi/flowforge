"""Signed portable definition bundles (U40)."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Protocol, Sequence

from .workflow_def import WorkflowDef

SCHEMA_VERSION = 1


class SigningPort(Protocol):
    def sign(self, payload: bytes) -> str: ...

    def verify(self, payload: bytes, signature: str) -> bool: ...


class BundleInvalid(ValueError):
    """Raised when a bundle document fails verification."""


def canonical_bytes(document: Any) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def checksum(definition: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(definition)).hexdigest()


def build_bundle(definitions: Sequence[Mapping[str, Any]], *, signer: SigningPort) -> dict[str, Any]:
    """Build a signed bundle from canonical workflow definitions."""
    if not definitions:
        raise BundleInvalid("bundle must contain at least one definition")
    normalized = [WorkflowDef.model_validate(dict(item)).model_dump(mode="json") for item in definitions]
    checksums = {str(item["key"]): checksum(item) for item in normalized}
    body = {
        "schema_version": SCHEMA_VERSION,
        "definitions": normalized,
        "checksums": checksums,
    }
    return {**body, "signature": signer.sign(canonical_bytes(body))}


def verify_bundle(document: Any, *, verifier: SigningPort) -> list[WorkflowDef]:
    """Verify schema, checksums and signature before returning definitions."""
    if not isinstance(document, dict):
        raise BundleInvalid("bundle must be an object")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise BundleInvalid("unsupported bundle schema version")
    definitions = document.get("definitions")
    checksums = document.get("checksums")
    if not isinstance(definitions, list) or not isinstance(checksums, dict):
        raise BundleInvalid("missing definitions or checksums")
    body = {
        "schema_version": SCHEMA_VERSION,
        "definitions": definitions,
        "checksums": checksums,
    }
    if not verifier.verify(canonical_bytes(body), str(document.get("signature", ""))):
        raise BundleInvalid("invalid bundle signature")
    result = []
    for item in definitions:
        if checksum(item) != checksums.get(str(item.get("key"))):
            raise BundleInvalid("checksum mismatch: " + str(item.get("key")))
        result.append(WorkflowDef.model_validate(item))
    return result
