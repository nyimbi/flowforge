"""SQLAlchemy-backed durable revocation list (P2-12).

Compatible with flowforge_jtbd_hub.token_revocation.RevocationList API.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flowforge._uuid7 import uuid7str
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .models import WorkflowRevokedToken


class SqlAlchemyRevocationList:
	"""Durable shared revocation list backed by workflow_revoked_tokens."""

	durable: bool = True

	def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
		assert session_factory is not None, "session_factory is required"
		self._sf = session_factory

	async def revoke(self, *, user_id: str, jti: str, ttl_seconds: int) -> None:
		if not user_id or not jti:
			raise ValueError("user_id and jti are required")
		now = datetime.now(timezone.utc)
		expires_at = datetime.fromtimestamp(now.timestamp() + max(1, int(ttl_seconds)), tz=timezone.utc)
		async with self._sf() as session:
			existing = await session.scalar(
				select(WorkflowRevokedToken).where(
					WorkflowRevokedToken.user_id == user_id,
					WorkflowRevokedToken.jti == jti,
				)
			)
			if existing is None:
				session.add(WorkflowRevokedToken(id=uuid7str(), user_id=user_id, jti=jti, expires_at=expires_at, revoked_at=now))
			else:
				existing.expires_at = expires_at
				existing.revoked_at = now
			await session.commit()

	async def is_revoked(self, *, user_id: str, jti: str) -> bool:
		if not user_id or not jti:
			return False
		now = datetime.now(timezone.utc)
		async with self._sf() as session:
			row = await session.scalar(
				select(WorkflowRevokedToken).where(
					WorkflowRevokedToken.user_id == user_id,
					WorkflowRevokedToken.jti == jti,
				)
			)
			if row is None:
				return False
			# Every write stores UTC. SQLite returns naive datetimes and Postgres
			# returns aware ones; replace() normalises both without a branch.
			expires = row.expires_at.replace(tzinfo=timezone.utc)
			if expires <= now:
				await session.delete(row)
				await session.commit()
				return False
			return True

	async def evict_expired(self) -> int:
		now = datetime.now(timezone.utc)
		async with self._sf() as session:
			rows = (await session.execute(select(WorkflowRevokedToken).where(WorkflowRevokedToken.expires_at <= now))).scalars().all()
			n = len(rows)
			for row in rows:
				await session.delete(row)
			if n:
				await session.commit()
			return n

	async def purge_all(self) -> None:
		async with self._sf() as session:
			rows = (await session.execute(select(WorkflowRevokedToken))).scalars().all()
			for row in rows:
				await session.delete(row)
			await session.commit()
