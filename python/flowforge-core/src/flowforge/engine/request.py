"""One request shape for every way a workflow is advanced.

HTTP handlers, timers, SLA escalations, signals, and replayed history all
call :func:`fire_request` with a :class:`FireRequest`. The request carries
the tenant, the principal, and an idempotency key. The key is recorded on the
instance when the transition applies, so a repeat of the same key does
nothing. A blocked request records nothing and can be retried with the same
key.

Applied keys are stored in ``instance.context["__idempotency__"]``, which the
host already persists, so no schema change is needed. Only the most recent
:data:`IDEMPOTENCY_RETENTION` keys are kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..dsl import WorkflowDef
from ..ports.types import Principal
from .fire import FireResult, Instance, fire

IDEMPOTENCY_RETENTION = 256
_CONTEXT_KEY = "__idempotency__"


@dataclass(frozen=True)
class FireRequest:
	"""Everything one advance of a workflow needs from its caller."""

	event: str
	tenant_id: str
	idempotency_key: str
	payload: dict[str, Any] | None = None
	principal: Principal | None = None
	jtbd_id: str | None = None
	jtbd_version: str | None = None
	trace_id: str | None = None

	def __post_init__(self) -> None:
		if not self.event:
			raise ValueError("FireRequest requires an event")
		if not self.tenant_id:
			raise ValueError("FireRequest requires a tenant_id")
		if not self.idempotency_key.strip():
			raise ValueError("FireRequest requires a non-blank idempotency_key")


async def fire_request(wd: WorkflowDef, instance: Instance, request: FireRequest, **kwargs: Any) -> FireResult:
	"""Apply *request* unless its idempotency key was already applied.

	A repeated key returns a ``FireResult`` with ``duplicate=True`` and leaves
	the instance untouched. Extra keyword arguments are passed to :func:`fire`.
	"""
	seen: list[str] = instance.context.get(_CONTEXT_KEY, [])
	if request.idempotency_key in seen:
		return _duplicate_result(wd, instance)

	result = await fire(
		wd,
		instance,
		request.event,
		payload=request.payload,
		principal=request.principal,
		tenant_id=request.tenant_id,
		jtbd_id=request.jtbd_id,
		jtbd_version=request.jtbd_version,
		trace_id=request.trace_id,
		**kwargs,
	)
	if result.blocked is None and result.matched_transition_id is not None:
		remembered = [*seen, request.idempotency_key][-IDEMPOTENCY_RETENTION:]
		instance.context[_CONTEXT_KEY] = remembered
	return result


def _duplicate_result(wd: WorkflowDef, instance: Instance) -> FireResult:
	state_def = next(s for s in wd.states if s.name == instance.state)
	return FireResult(
		instance=instance,
		matched_transition_id=None,
		planned_effects=[],
		new_state=instance.state,
		terminal=state_def.kind.startswith("terminal"),
		duplicate=True,
	)


__all__ = ["IDEMPOTENCY_RETENTION", "FireRequest", "fire_request"]
