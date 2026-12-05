"""SQLAlchemy-backed durable idempotency store (P1-6/P2-12).

Provides multi-worker safe claim/record/replay semantics for the FastAPI
runtime router's Idempotency-Key handling.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from flowforge._uuid7 import uuid7str
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .models import WorkflowIdempotencyKey


@dataclass(frozen=True)
class IdempotencyClaim:
	kind: str
	response_status: int | None = None
	response_body: dict[str, Any] | None = None


class SqlAlchemyIdempotencyStore:
	"""Durable shared idempotency store backed by workflow_idempotency_keys."""

	durable: bool = True

	def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
		assert session_factory is not None, "session_factory is required"
		self._sf = session_factory

	async def claim(
		self,
		*,
		tenant_id: str,
		idempotency_key: str,
		request_fingerprint: str,
	) -> IdempotencyClaim:
		assert tenant_id, "tenant_id required"
		assert idempotency_key, "idempotency_key required"
		now = datetime.now(timezone.utc)
		async with self._sf() as session:
			existing = await session.scalar(
				select(WorkflowIdempotencyKey).where(
					WorkflowIdempotencyKey.tenant_id == tenant_id,
					WorkflowIdempotencyKey.idempotency_key == idempotency_key,
				)
			)
			if existing is None:
				session.add(
					WorkflowIdempotencyKey(
						id=uuid7str(),
						tenant_id=tenant_id,
						idempotency_key=idempotency_key,
						request_fingerprint=request_fingerprint,
						in_flight=True,
						created_at=now,
						updated_at=now,
					)
				)
				try:
					await session.commit()
					return IdempotencyClaim(kind="miss")
				except IntegrityError:  # pragma: no cover - lost-race path, see note below
					await session.rollback()
					# Lost race; re-read. Reachable only with concurrent inserts on
					# Postgres; the in-memory SQLite fixture cannot reproduce it.
					existing = await session.scalar(
						select(WorkflowIdempotencyKey).where(
							WorkflowIdempotencyKey.tenant_id == tenant_id,
							WorkflowIdempotencyKey.idempotency_key == idempotency_key,
						)
					)
					if existing is None:
						return IdempotencyClaim(kind="conflict")

			if (
				existing.request_fingerprint != request_fingerprint
				or bool(existing.in_flight)
			):
				return IdempotencyClaim(kind="conflict")
			return IdempotencyClaim(
				kind="replay",
				response_status=int(existing.response_status) if existing.response_status is not None else None,
				response_body=dict(existing.response_body or {}),
			)

	async def record(
		self,
		*,
		tenant_id: str,
		idempotency_key: str,
		request_fingerprint: str,
		response_status: int,
		response_body: dict[str, Any],
	) -> None:
		assert tenant_id, "tenant_id required"
		assert idempotency_key, "idempotency_key required"
		now = datetime.now(timezone.utc)
		async with self._sf() as session:
			row = await session.scalar(
				select(WorkflowIdempotencyKey).where(
					WorkflowIdempotencyKey.tenant_id == tenant_id,
					WorkflowIdempotencyKey.idempotency_key == idempotency_key,
				)
			)
			if row is None:
				session.add(
					WorkflowIdempotencyKey(
						id=uuid7str(),
						tenant_id=tenant_id,
						idempotency_key=idempotency_key,
						request_fingerprint=request_fingerprint,
						response_status=response_status,
						response_body=dict(response_body),
						in_flight=False,
						created_at=now,
						updated_at=now,
					)
				)
			else:
				row.request_fingerprint = request_fingerprint
				row.response_status = response_status
				row.response_body = dict(response_body)
				row.in_flight = False
				row.updated_at = now
			await session.commit()

	async def clear(self) -> None:
		"""Test helper: delete all rows (admin-scoped in tests only)."""
		async with self._sf() as session:
			rows = (await session.execute(select(WorkflowIdempotencyKey))).scalars().all()
			for row in rows:
				await session.delete(row)
			await session.commit()
