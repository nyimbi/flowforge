"""Definition deployment lifecycle — blue/green and canary rollouts (P1).

The engine pins each instance to ``(def_key, def_version)``. A deployment
is a host-side control record that decides *which* of two published
versions new instances are pinned to. Rollout decisions are deterministic
(hash of the subject key) so they are reproducible across hosts and safe
to replay from the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from hashlib import sha256
from typing import Any, Callable, Mapping

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Index, Integer, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UuidStr


def _utcnow() -> datetime:
	return datetime.now(timezone.utc)


class RolloutStrategy(StrEnum):
	IMMEDIATE = "immediate"
	BLUE_GREEN = "blue_green"
	CANARY = "canary"


class RolloutStatus(StrEnum):
	PREPARED = "prepared"
	RUNNING = "running"
	PAUSED = "paused"
	COMPLETED = "completed"
	ROLLED_BACK = "rolled_back"


class PipelineStage(StrEnum):
	VALIDATE = "validate"
	BUILD = "build"
	SHADOW = "shadow"
	CANARY = "canary"
	PROMOTE = "promote"
	DONE = "done"


CANARY_STEPS: tuple[int, ...] = (5, 25, 50, 100)

_STAGE_ORDER: tuple[PipelineStage, ...] = (
	PipelineStage.VALIDATE,
	PipelineStage.BUILD,
	PipelineStage.SHADOW,
	PipelineStage.CANARY,
	PipelineStage.PROMOTE,
	PipelineStage.DONE,
)

_GATES: dict[PipelineStage, tuple[str, ...]] = {
	PipelineStage.VALIDATE: ("schema_valid", "semver_valid"),
	PipelineStage.BUILD: ("checksum_recorded",),
	PipelineStage.SHADOW: ("shadow_smoke_passed",),
	PipelineStage.CANARY: ("error_budget_ok",),
	PipelineStage.PROMOTE: ("signoff_recorded",),
	PipelineStage.DONE: (),
}

_ALLOWED_TRANSITIONS: dict[RolloutStatus, frozenset[RolloutStatus]] = {
	RolloutStatus.PREPARED: frozenset({RolloutStatus.RUNNING, RolloutStatus.ROLLED_BACK}),
	RolloutStatus.RUNNING: frozenset({
		RolloutStatus.PAUSED, RolloutStatus.COMPLETED, RolloutStatus.ROLLED_BACK,
	}),
	RolloutStatus.PAUSED: frozenset({RolloutStatus.RUNNING, RolloutStatus.ROLLED_BACK}),
	RolloutStatus.COMPLETED: frozenset(),
	RolloutStatus.ROLLED_BACK: frozenset(),
}


class DeploymentRequest(BaseModel):
	"""Body for starting a deployment. Extra keys are rejected."""

	model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

	def_key: str = Field(min_length=1, max_length=255)
	blue_version: str = Field(min_length=1, max_length=64)
	green_version: str = Field(min_length=1, max_length=64)
	strategy: RolloutStrategy = RolloutStrategy.CANARY
	requested_by: str = Field(min_length=1, max_length=128)


@dataclass(frozen=True)
class StageResult:
	"""Outcome of running one pipeline stage's gates."""

	stage: PipelineStage
	passed: bool
	failed_gates: tuple[str, ...]
	next_stage: PipelineStage


def bucket_for(subject: str) -> int:
	"""Stable 0-99 bucket for *subject* — never rehash a mutable field."""
	return int.from_bytes(sha256(subject.encode("utf-8")).digest()[:2], "big") % 100


def select_version(
	*,
	blue: str,
	green: str,
	strategy: RolloutStrategy | str,
	percentage: int,
	subject: str,
) -> str:
	"""Pick the version a new instance pins to.

	``immediate`` is green-only; ``blue_green`` switches atomically at
	100%; ``canary`` splits deterministically by ``subject`` hash.
	"""
	strategy = RolloutStrategy(str(strategy))
	if strategy is RolloutStrategy.IMMEDIATE:
		return green
	if strategy is RolloutStrategy.BLUE_GREEN:
		return green if percentage >= 100 else blue
	if percentage <= 0:
		return blue
	if percentage >= 100:
		return green
	return green if bucket_for(subject) < percentage else blue


def next_percentage(current: int) -> int:
	"""Next canary step, clamped to 100."""
	for step in CANARY_STEPS:
		if step > current:
			return step
	return 100


def ensure_transition(current: RolloutStatus | str, target: RolloutStatus | str) -> None:
	"""Refuse illegal rollout state changes; ``ValueError`` carries the reason."""
	current = RolloutStatus(str(current))
	target = RolloutStatus(str(target))
	if target not in _ALLOWED_TRANSITIONS[current]:
		raise ValueError(f"illegal rollout transition: {current} -> {target}")


def gates_for(stage: PipelineStage | str) -> tuple[str, ...]:
	"""Named evidence keys that must be true before *stage* may complete."""
	return _GATES[PipelineStage(str(stage))]


def run_stage(
	stage: PipelineStage | str,
	evidence: Mapping[str, Any],
	*,
	check: Callable[[str], bool] | None = None,
) -> StageResult:
	"""Evaluate a pipeline stage's gates and return the resulting state.

	``check`` defaults to truthiness of ``evidence[key]``; hosts can inject
	a stricter predicate (e.g. a numeric error-rate budget).
	"""
	stage = PipelineStage(str(stage))
	verify = check or (lambda key: bool(evidence.get(key)))
	failed = tuple(name for name in gates_for(stage) if not verify(name))
	index = _STAGE_ORDER.index(stage)
	next_stage = _STAGE_ORDER[min(index + 1, len(_STAGE_ORDER) - 1)]
	return StageResult(stage=stage, passed=not failed, failed_gates=failed, next_stage=next_stage)


class WorkflowDeployment(Base):
	"""One rollout of ``green_version`` over ``blue_version`` for a key."""

	__tablename__ = "workflow_deployments"

	id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
	tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
	def_key: Mapped[str] = mapped_column(String(255), nullable=False)
	blue_version: Mapped[str] = mapped_column(String(64), nullable=False)
	green_version: Mapped[str] = mapped_column(String(64), nullable=False)
	strategy: Mapped[str] = mapped_column(String(24), nullable=False)
	status: Mapped[str] = mapped_column(String(24), nullable=False, default=RolloutStatus.PREPARED.value)
	stage: Mapped[str] = mapped_column(String(24), nullable=False, default=PipelineStage.VALIDATE.value)
	canary_percentage: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
	requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
	evidence: Mapped[dict[str, Any]] = mapped_column(
		__import__("sqlalchemy").JSON(), nullable=False, default=dict
	)
	created_at: Mapped[datetime] = mapped_column(
		__import__("sqlalchemy").DateTime(timezone=True), nullable=False, default=_utcnow
	)
	updated_at: Mapped[datetime] = mapped_column(
		__import__("sqlalchemy").DateTime(timezone=True), nullable=False,
		default=_utcnow, onupdate=_utcnow,
	)
	completed_at: Mapped[datetime | None] = mapped_column(
		__import__("sqlalchemy").DateTime(timezone=True), nullable=True, default=None
	)
	rolled_back_at: Mapped[datetime | None] = mapped_column(
		__import__("sqlalchemy").DateTime(timezone=True), nullable=True, default=None
	)

	__table_args__ = (
		UniqueConstraint("tenant_id", "id", name="uq_workflow_deployments_tenant_id"),
		Index("ix_workflow_deployments_key", "tenant_id", "def_key", "status"),
	)


class SqlAlchemyDeploymentStore:
	"""Durable deployment records, scoped by tenant."""

	def __init__(self, session_factory):
		self._sf = session_factory

	async def create(self, request: DeploymentRequest, *, tenant_id: str) -> WorkflowDeployment:
		from flowforge.ids import new_id

		record = WorkflowDeployment(
			id=new_id(), tenant_id=tenant_id, def_key=request.def_key,
			blue_version=request.blue_version, green_version=request.green_version,
			strategy=str(request.strategy), status=RolloutStatus.PREPARED.value,
			stage=PipelineStage.VALIDATE.value, canary_percentage=0,
			requested_by=request.requested_by, evidence={},
		)
		async with self._sf() as session:
			session.add(record)
			await session.commit()
			await session.refresh(record)
		return record

	async def get(self, deployment_id: str, *, tenant_id: str) -> WorkflowDeployment | None:
		async with self._sf() as session:
			result = await session.execute(
				select(WorkflowDeployment).where(
					WorkflowDeployment.id == deployment_id,
					WorkflowDeployment.tenant_id == tenant_id,
				)
			)
			return result.scalars().first()

	async def list(self, *, tenant_id: str, def_key: str | None = None) -> list[WorkflowDeployment]:
		async with self._sf() as session:
			statement = select(WorkflowDeployment).where(
				WorkflowDeployment.tenant_id == tenant_id
			)
			if def_key:
				statement = statement.where(WorkflowDeployment.def_key == def_key)
			result = await session.execute(statement.order_by(WorkflowDeployment.created_at.desc()))
			return list(result.scalars().all())

	async def save(self, record: WorkflowDeployment) -> None:
		async with self._sf() as session:
			await session.merge(record)
			await session.commit()

	async def active_for(self, *, tenant_id: str, def_key: str) -> WorkflowDeployment | None:
		"""The single rollout currently routing new instances, if any."""
		async with self._sf() as session:
			result = await session.execute(
				select(WorkflowDeployment).where(
					WorkflowDeployment.tenant_id == tenant_id,
					WorkflowDeployment.def_key == def_key,
					WorkflowDeployment.status.in_(
						[RolloutStatus.RUNNING.value, RolloutStatus.PAUSED.value]
					),
				).order_by(WorkflowDeployment.created_at.desc()).limit(1)
			)
			return result.scalars().first()

	async def resolve_version(
		self, *, tenant_id: str, def_key: str, subject: str, fallback: str
	) -> str:
		"""Version a new instance should pin to, or *fallback* when idle."""
		record = await self.active_for(tenant_id=tenant_id, def_key=def_key)
		if record is None:
			return fallback
		return select_version(
			blue=record.blue_version, green=record.green_version,
			strategy=record.strategy, percentage=record.canary_percentage,
			subject=subject,
		)
