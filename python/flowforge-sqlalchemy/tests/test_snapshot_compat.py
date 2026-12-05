"""Snapshot store: sequence-number compatibility and token persistence.

Instances built before the P2-10 monotonic sequence counter carried seq 0,
and the store falls back to len(history) as the optimistic-lock version.
These tests pin both sides of that rule, plus token round-trips.
"""

from __future__ import annotations

import pytest
from flowforge.dsl import WorkflowDef
from flowforge.engine import new_instance
from flowforge.engine.tokens import Token
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flowforge_sqlalchemy.models import WorkflowInstanceSnapshot
from flowforge_sqlalchemy.snapshot_store import SqlAlchemySnapshotStore

TENANT = "tenant-compat"


def _wd() -> WorkflowDef:
	return WorkflowDef.model_validate({
		"key": "compat",
		"version": "1",
		"subject_kind": "order",
		"initial_state": "a",
		"states": [
			{"name": "a", "kind": "manual_review"},
			{"name": "b", "kind": "manual_review"},
			{"name": "c", "kind": "terminal_success"},
		],
		"transitions": [
			{"id": "go", "event": "go", "from_state": "a", "to_state": "b"},
			{"id": "finish", "event": "finish", "from_state": "b", "to_state": "c"},
		],
	})


def _store(session_factory: async_sessionmaker[AsyncSession]) -> SqlAlchemySnapshotStore:
	return SqlAlchemySnapshotStore(session_factory, tenant_id=TENANT)


async def test_create_keeps_explicit_seq(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	instance.seq = 3
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded is not None
	assert loaded.seq == 3


async def test_put_keeps_explicit_seq(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	instance.seq = 2
	instance.history.append("a-(go:go)->b")
	await store.put(instance, tenant_id=TENANT)
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded.seq == 2


async def test_put_with_legacy_zero_seq_uses_history_length(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	instance.history.extend(["h1", "h2"])
	await store.put(instance, tenant_id=TENANT)
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded.seq == 2


async def test_compare_and_put_advances_from_expected_seq(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	instance.seq = 1
	await store.compare_and_put(instance, expected_seq=0)
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded.seq == 1


async def test_compare_and_put_legacy_zero_seq_uses_history_length(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	instance.history.append("a-(go:go)->b")
	await store.compare_and_put(instance, expected_seq=0)
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded.seq == 1


async def test_tokens_round_trip_through_snapshot(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	instance.tokens.add(Token(id="tok-1", region="a", state="b", context={"index": 0}))
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	tokens = loaded.tokens.list()
	assert [(t.id, t.region, t.state, t.context) for t in tokens] == [
		("tok-1", "a", "b", {"index": 0})
	]


async def test_corrupt_seq_falls_back_to_history_length(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	instance.history.append("a-(go:go)->b")
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	async with session_factory() as session:
		row = await session.scalar(
			select(WorkflowInstanceSnapshot).where(WorkflowInstanceSnapshot.instance_id == instance.id)
		)
		body = dict(row.body)
		body["seq"] = "not-a-number"
		await session.execute(
			update(WorkflowInstanceSnapshot)
			.where(WorkflowInstanceSnapshot.instance_id == instance.id)
			.values(body=body)
		)
		await session.commit()
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded.seq == 1


async def test_non_dict_token_entries_are_skipped(session_factory):
	wd = _wd()
	instance = new_instance(wd)
	instance.tokens.add(Token(id="tok-2", region="a", state="b"))
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	async with session_factory() as session:
		row = await session.scalar(
			select(WorkflowInstanceSnapshot).where(WorkflowInstanceSnapshot.instance_id == instance.id)
		)
		body = dict(row.body)
		body["tokens"] = list(body.get("tokens") or []) + ["junk"]
		await session.execute(
			update(WorkflowInstanceSnapshot)
			.where(WorkflowInstanceSnapshot.instance_id == instance.id)
			.values(body=body)
		)
		await session.commit()
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert [t.id for t in loaded.tokens.list()] == ["tok-2"]


@pytest.mark.parametrize("bad_seq", [None, [1], {"x": 1}])
async def test_non_scalar_seq_also_falls_back(session_factory, bad_seq):
	wd = _wd()
	instance = new_instance(wd)
	instance.history.append("h")
	store = _store(session_factory)
	await store.create_instance(instance, workflow_def=wd, tenant_id=TENANT)
	async with session_factory() as session:
		row = await session.scalar(
			select(WorkflowInstanceSnapshot).where(WorkflowInstanceSnapshot.instance_id == instance.id)
		)
		body = dict(row.body)
		body["seq"] = bad_seq
		await session.execute(
			update(WorkflowInstanceSnapshot)
			.where(WorkflowInstanceSnapshot.instance_id == instance.id)
			.values(body=body)
		)
		await session.commit()
	loaded = await store.get_for_tenant(instance.id, tenant_id=TENANT)
	assert loaded.seq == 1
