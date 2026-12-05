"""A blocked fire is recorded in the audit trail and changes nothing else."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flowforge.dsl import WorkflowDef
from flowforge.engine.fire import new_instance
from flowforge_sqlalchemy.models import WorkflowEvent
from flowforge_sqlalchemy.snapshot_store import SqlAlchemySnapshotStore


def _wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "claim",
		"version": "1.0.0",
		"subject_kind": "claim",
		"initial_state": "draft",
		"states": [
			{"name": "draft", "kind": "manual_review"},
			{"name": "review", "kind": "manual_review"},
		],
		"transitions": [
			{"id": "submit", "event": "submit", "from_state": "draft", "to_state": "review"},
		],
	})


async def test_a_blocked_fire_writes_its_audit_event_and_no_workflow_event(
	session_factory: async_sessionmaker[AsyncSession], tenant_id: str
) -> None:
	wd = _wd()
	instance = new_instance(wd)
	audits: list[object] = []

	class AuditSink:
		async def record_in_connection(self, conn: object, event: object) -> None:
			audits.append(event)

	store = SqlAlchemySnapshotStore(session_factory, tenant_id=tenant_id, audit_sink=AuditSink())
	await store.create_instance(instance, workflow_def=wd, tenant_id=tenant_id)

	result = await store.fire_and_commit(wd=wd, instance=instance, event="approve", tenant_id=tenant_id)

	assert result.blocked is not None
	assert [a.kind for a in audits] == ["wf.claim.blocked"]
	assert audits[0].payload["reason"] == "no_matching_transition"
	async with session_factory() as session:
		count = await session.scalar(select(func.count()).select_from(WorkflowEvent))
	assert count == 0
