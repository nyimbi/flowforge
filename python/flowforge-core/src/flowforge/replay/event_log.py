"""Canonical portable event log format (U30)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

CANONICAL_VERSION = 1


class EventLogError(ValueError):
    """Raised when an event log document is invalid."""


def canonical_json(document: Any) -> bytes:
    """Canonical bytes: sorted keys, compact separators, UTC timestamps."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), default=_encode).encode()


def _encode(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    raise EventLogError(f"unsupported canonical value: {type(value).__name__}")


def export_event_log(events: Sequence[Mapping[str, Any]], *, instance_id: str,
                     def_key: str, def_version: str) -> dict[str, Any]:
    """Build a canonical event-log document from ordered event rows."""
    ordered = sorted(events, key=lambda item: int(item.get("seq", 0)))
    normalized = []
    for event in ordered:
        normalized.append({
            "seq": int(event["seq"]),
            "event": str(event["event"]),
            "from_state": event.get("from_state"),
            "to_state": event.get("to_state"),
            "occurred_at": _timestamp(event["occurred_at"]),
            "payload": event.get("payload") or {},
        })
    document = {
        "schema_version": CANONICAL_VERSION,
        "instance_id": instance_id,
        "def_key": def_key,
        "def_version": def_version,
        "events": normalized,
    }
    document["checksum"] = hashlib.sha256(canonical_json(
        {key: value for key, value in document.items() if key != "checksum"}
    )).hexdigest()
    return document


def _timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def validate_event_log(document: Any) -> None:
    """Check the canonical schema and checksum without mutating input."""
    if not isinstance(document, dict):
        raise EventLogError("event log must be an object")
    if document.get("schema_version") != CANONICAL_VERSION:
        raise EventLogError("unsupported event log schema version")
    for key in ("instance_id", "def_key", "def_version", "events", "checksum"):
        if key not in document:
            raise EventLogError(f"missing event log field: {key}")
    if not isinstance(document["events"], list):
        raise EventLogError("events must be a list")
    body = {key: value for key, value in document.items() if key != "checksum"}
    digest = hashlib.sha256(canonical_json(body)).hexdigest()
    if digest != document["checksum"]:
        raise EventLogError("event log checksum mismatch")


def import_event_log(document: Any, *, tenant_id: str, insert: Any) -> int:
    """Validate and insert rows idempotently through a host-supplied callback."""
    validate_event_log(document)
    count = 0
    for event in document["events"]:
        inserted = insert(
            tenant_id=tenant_id,
            instance_id=document["instance_id"],
            seq=event["seq"],
            event=event["event"],
            from_state=event.get("from_state"),
            to_state=event.get("to_state"),
            occurred_at=event["occurred_at"],
            payload=event.get("payload") or {},
        )
        count += int(bool(inserted))
    return count
