"""ORM models for M2 human tasks (r4)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JsonB, UuidStr


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HumanTask(Base):
    __tablename__ = "human_tasks"

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(128), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    assignee_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    form_spec_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    allowed_events: Mapped[list[str]] = mapped_column(JsonB(), nullable=False, default=list)
    candidate_ids: Mapped[list[str]] = mapped_column(JsonB(), nullable=False, default=list)
    candidates_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    form_values: Mapped[dict[str, Any]] = mapped_column(JsonB(), nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    completion_event: Mapped[str | None] = mapped_column(String(128), nullable=True)
    completion_payload: Mapped[dict[str, Any] | None] = mapped_column(JsonB(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        UniqueConstraint("instance_id", "state", "seq",
                         name="uq_human_task_instance_state_seq"),
        CheckConstraint("priority between -10 and 10", name="ck_human_task_priority"),
        CheckConstraint("status in ('open','claimed','completed','cancelled')",
                        name="ck_human_task_status"),
        Index("ix_human_tasks_inbox", "tenant_id", "status", "due_at", "id"),
        Index("ix_human_tasks_assignee", "tenant_id", "assignee_id", "status"),
    )


class HumanTaskCandidate(Base):
    __tablename__ = "human_task_candidates"

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        UuidStr(), ForeignKey("human_tasks.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    principal_id: Mapped[str] = mapped_column(String(128), nullable=False)

    __table_args__ = (
        UniqueConstraint("task_id", "principal_id", name="uq_htc_task_principal"),
        Index("ix_candidates_principal", "tenant_id", "principal_id"),
    )


class HumanTaskDelegation(Base):
    __tablename__ = "human_task_delegations"

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    task_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    from_principal_id: Mapped[str] = mapped_column(String(128), nullable=False)
    to_principal_id: Mapped[str] = mapped_column(String(128), nullable=False)
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
