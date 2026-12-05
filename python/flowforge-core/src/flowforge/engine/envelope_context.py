"""Typed, read-only view of the context an engine envelope carries.

The engine writes tenant, instance, correlation, JTBD provenance, and the
execution policy into each envelope body. Handlers call
:meth:`ExecutionContext.from_envelope` to read those fields without
re-parsing the body.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..ports.types import OutboxEnvelope


@dataclass(frozen=True)
class ExecutionContext:
	tenant_id: str
	kind: str
	correlation_id: str | None
	instance_id: str | None
	jtbd_id: str | None
	jtbd_version: str | None
	execution: dict[str, Any] | None
	actor_user_id: str | None = None
	trace_id: str | None = None

	@classmethod
	def from_envelope(cls, envelope: OutboxEnvelope) -> "ExecutionContext":
		body: dict[str, Any] = envelope.body or {}
		execution = body.get("execution")
		if execution is not None and not isinstance(execution, dict):
			raise ValueError(f"envelope {envelope.kind!r}: 'execution' must be an object")
		return cls(
			tenant_id=envelope.tenant_id,
			kind=envelope.kind,
			correlation_id=envelope.correlation_id,
			instance_id=body.get("instance_id"),
			jtbd_id=body.get("jtbd_id"),
			jtbd_version=body.get("jtbd_version"),
			execution=execution,
			actor_user_id=body.get("actor_user_id"),
			trace_id=body.get("trace_id"),
		)


__all__ = ["ExecutionContext"]
