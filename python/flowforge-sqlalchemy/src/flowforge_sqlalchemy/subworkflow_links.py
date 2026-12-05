"""Sub-workflow links (M3)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UuidStr


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowInstanceLink(Base):
    __tablename__ = "workflow_instance_links"

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    parent_instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    child_instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True)
    parent_def_key: Mapped[str] = mapped_column(String(255), nullable=False)
    child_def_key: Mapped[str] = mapped_column(String(255), nullable=False)
    child_def_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), nullable=False, default=_utcnow)
