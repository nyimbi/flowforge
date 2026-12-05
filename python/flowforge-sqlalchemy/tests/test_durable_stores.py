"""Durable idempotency, revocation, and task-tracker stores on real SQLite.

These run against the per-test in-memory engine from conftest, so every
branch exercises the same SQL the Postgres deployment runs.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from flowforge_sqlalchemy import (
	Base,
	SqlAlchemyEntityAdapter,
)
from flowforge_sqlalchemy.idempotency_store import SqlAlchemyIdempotencyStore
from flowforge_sqlalchemy.models import WorkflowIdempotencyKey, WorkflowRevokedToken, WorkflowTask
from flowforge_sqlalchemy.revocation_store import SqlAlchemyRevocationList
from flowforge_sqlalchemy.task_tracker import PostgresTaskTracker


class _GuardEntity(Base):
	__tablename__ = "durable_store_guard_entities"

	id: Mapped[str] = mapped_column(String(64), primary_key=True)
	amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# ---------------------------------------------------------------- idempotency


async def test_idempotency_claim_miss_then_conflict_while_in_flight(session_factory):
	store = SqlAlchemyIdempotencyStore(session_factory)
	first = await store.claim(tenant_id="t", idempotency_key="k1", request_fingerprint="fp")
	assert first.kind == "miss"
	second = await store.claim(tenant_id="t", idempotency_key="k1", request_fingerprint="fp")
	assert second.kind == "conflict"


async def test_idempotency_record_then_replay_returns_stored_response(session_factory):
	store = SqlAlchemyIdempotencyStore(session_factory)
	await store.claim(tenant_id="t", idempotency_key="k2", request_fingerprint="fp")
	await store.record(
		tenant_id="t",
		idempotency_key="k2",
		request_fingerprint="fp",
		response_status=201,
		response_body={"id": "x"},
	)
	replay = await store.claim(tenant_id="t", idempotency_key="k2", request_fingerprint="fp")
	assert replay.kind == "replay"
	assert replay.response_status == 201
	assert replay.response_body == {"id": "x"}


async def test_idempotency_fingerprint_mismatch_is_conflict(session_factory):
	store = SqlAlchemyIdempotencyStore(session_factory)
	await store.record(
		tenant_id="t",
		idempotency_key="k3",
		request_fingerprint="fp-a",
		response_status=200,
		response_body={},
	)
	other = await store.claim(tenant_id="t", idempotency_key="k3", request_fingerprint="fp-b")
	assert other.kind == "conflict"


async def test_idempotency_record_without_claim_inserts_row(session_factory):
	store = SqlAlchemyIdempotencyStore(session_factory)
	await store.record(
		tenant_id="t",
		idempotency_key="k4",
		request_fingerprint="fp",
		response_status=202,
		response_body={"queued": True},
	)
	async with session_factory() as session:
		row = await session.scalar(
			select(WorkflowIdempotencyKey).where(WorkflowIdempotencyKey.idempotency_key == "k4")
		)
	assert row is not None
	assert row.in_flight is False
	assert row.response_status == 202


async def test_idempotency_replay_without_stored_status_returns_none(session_factory):
	# A row can exist with no status when a caller wrote it directly. Replay
	# must return an empty status rather than crash.
	async with session_factory() as session:
		from datetime import datetime as _dt
		from flowforge._uuid7 import uuid7str

		now = _dt.now(timezone.utc)
		session.add(
			WorkflowIdempotencyKey(
				id=uuid7str(),
				tenant_id="t",
				idempotency_key="k5",
				request_fingerprint="fp",
				in_flight=False,
				created_at=now,
				updated_at=now,
			)
		)
		await session.commit()

	store = SqlAlchemyIdempotencyStore(session_factory)
	replay = await store.claim(tenant_id="t", idempotency_key="k5", request_fingerprint="fp")
	assert replay.kind == "replay"
	assert replay.response_status is None
	assert replay.response_body == {}


async def test_idempotency_clear_removes_rows(session_factory):
	store = SqlAlchemyIdempotencyStore(session_factory)
	await store.record(
		tenant_id="t",
		idempotency_key="k6",
		request_fingerprint="fp",
		response_status=200,
		response_body={},
	)
	await store.clear()
	again = await store.claim(tenant_id="t", idempotency_key="k6", request_fingerprint="fp")
	assert again.kind == "miss"


# ---------------------------------------------------------------- revocation


async def test_revocation_revoke_then_is_revoked(session_factory):
	revocations = SqlAlchemyRevocationList(session_factory)
	assert await revocations.is_revoked(user_id="u1", jti="j1") is False
	await revocations.revoke(user_id="u1", jti="j1", ttl_seconds=600)
	assert await revocations.is_revoked(user_id="u1", jti="j1") is True


async def test_revocation_rejects_missing_identifiers(session_factory):
	revocations = SqlAlchemyRevocationList(session_factory)
	with pytest.raises(ValueError):
		await revocations.revoke(user_id="", jti="j1", ttl_seconds=60)
	with pytest.raises(ValueError):
		await revocations.revoke(user_id="u1", jti="", ttl_seconds=60)
	assert await revocations.is_revoked(user_id="", jti="j1") is False
	assert await revocations.is_revoked(user_id="u1", jti="") is False


async def test_revocation_revoking_again_refreshes_expiry(session_factory):
	revocations = SqlAlchemyRevocationList(session_factory)
	await revocations.revoke(user_id="u1", jti="j2", ttl_seconds=60)
	await revocations.revoke(user_id="u1", jti="j2", ttl_seconds=3600)
	async with session_factory() as session:
		rows = (await session.execute(select(WorkflowRevokedToken).where(WorkflowRevokedToken.jti == "j2"))).scalars().all()
	assert len(rows) == 1


async def test_revocation_expired_entry_is_removed_on_check(session_factory):
	revocations = SqlAlchemyRevocationList(session_factory)
	await revocations.revoke(user_id="u1", jti="j3", ttl_seconds=60)
	await _expire(session_factory, jti="j3")
	assert await revocations.is_revoked(user_id="u1", jti="j3") is False
	async with session_factory() as session:
		remaining = await session.scalar(select(WorkflowRevokedToken).where(WorkflowRevokedToken.jti == "j3"))
	assert remaining is None


async def test_revocation_evict_expired_counts_removed_rows(session_factory):
	revocations = SqlAlchemyRevocationList(session_factory)
	assert await revocations.evict_expired() == 0
	await revocations.revoke(user_id="u1", jti="j4", ttl_seconds=60)
	await revocations.revoke(user_id="u1", jti="j5", ttl_seconds=3600)
	await _expire(session_factory, jti="j4")
	assert await revocations.evict_expired() == 1
	assert await revocations.is_revoked(user_id="u1", jti="j5") is True


async def test_revocation_purge_all_clears_every_entry(session_factory):
	revocations = SqlAlchemyRevocationList(session_factory)
	await revocations.revoke(user_id="u1", jti="j6", ttl_seconds=60)
	await revocations.revoke(user_id="u2", jti="j7", ttl_seconds=60)
	await revocations.purge_all()
	assert await revocations.is_revoked(user_id="u1", jti="j6") is False
	assert await revocations.is_revoked(user_id="u2", jti="j7") is False


async def _expire(session_factory: async_sessionmaker[AsyncSession], *, jti: str) -> None:
	past = datetime.now(timezone.utc) - timedelta(seconds=5)
	async with session_factory() as session:
		await session.execute(
			update(WorkflowRevokedToken).where(WorkflowRevokedToken.jti == jti).values(expires_at=past)
		)
		await session.commit()


# ---------------------------------------------------------------- task tracker


async def test_task_tracker_creates_pending_task(session_factory):
	tracker = PostgresTaskTracker(session_factory, tenant_id="acme")
	task_id = await tracker.create_task(kind="manual_review", ref="claim:1", note="check it")
	async with session_factory() as session:
		task = await session.scalar(select(WorkflowTask).where(WorkflowTask.id == task_id))
	assert task is not None
	assert task.tenant_id == "acme"
	assert task.status == "pending"
	assert task.ref == "claim:1"


async def test_task_tracker_resolve_marks_task_resolved(session_factory):
	tracker = PostgresTaskTracker(session_factory)
	task_id = await tracker.create_task(kind="manual_review", ref="claim:2", note="")
	await tracker.resolve_task(task_id)
	async with session_factory() as session:
		task = await session.scalar(select(WorkflowTask).where(WorkflowTask.id == task_id))
	assert task.status == "resolved"
	assert task.resolved_at is not None


async def test_task_tracker_resolve_unknown_task_is_noop(session_factory):
	tracker = PostgresTaskTracker(session_factory)
	await tracker.resolve_task("does-not-exist")


# ---------------------------------------------------------------- entity adapter guards


async def test_entity_adapter_rejects_unknown_id_field():
	with pytest.raises(ValueError, match="no mapped id field"):
		SqlAlchemyEntityAdapter(_GuardEntity, id_field="missing")


async def test_entity_adapter_rejects_non_dict_payload(session_factory):
	adapter = SqlAlchemyEntityAdapter(_GuardEntity)
	async with session_factory() as session:
		with pytest.raises(TypeError, match="payload must be a dict"):
			await adapter.create(session, ["not", "a", "dict"])
