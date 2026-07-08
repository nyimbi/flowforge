"""Runtime adapter protocols for production store implementations."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from flowforge.dsl import WorkflowDef
from flowforge.engine import FireResult, Instance
from flowforge.ports.types import Principal


@runtime_checkable
class RuntimeUnitOfWork(Protocol):
	"""Store that can fire an event and persist all effects atomically."""

	async def fire_and_commit(
		self,
		*,
		wd: WorkflowDef,
		instance: Instance,
		event: str,
		payload: dict[str, Any] | None,
		principal: Principal,
		tenant_id: str,
	) -> FireResult:
		"""Fire and commit one workflow event as a single unit of work."""
		...


@runtime_checkable
class OptimisticSnapshotStore(Protocol):
	"""Store that can compare-and-set a fired snapshot."""

	async def compare_and_put(self, instance: Instance, *, expected_seq: int) -> None:
		"""Persist ``instance`` only when the stored sequence matches."""
		...


__all__ = ["OptimisticSnapshotStore", "RuntimeUnitOfWork"]
