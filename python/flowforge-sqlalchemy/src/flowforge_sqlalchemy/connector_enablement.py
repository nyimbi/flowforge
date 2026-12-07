"""Tenant-scoped connector enablement (U10)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, String, select
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowConnectorEnablement(Base):
    __tablename__ = "workflow_connector_enablement"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    connector_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    credentials_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    health: Mapped[str] = mapped_column(String(32), nullable=False, default="unconfigured")
    updated_at: Mapped[datetime] = mapped_column(
        __import__("sqlalchemy").DateTime(timezone=True), nullable=False, default=_utcnow,
    )


class SqlAlchemyConnectorEnablement:
    """Enable, disable and inspect connectors for one tenant."""

    def __init__(self, session_factory: Any) -> None:
        self._sf = session_factory

    async def enable(
        self, *, tenant_id: str, connector_id: str, credentials_ref: str | None = None,
    ) -> WorkflowConnectorEnablement:
        async with self._sf() as session:
            row = await session.get(
                WorkflowConnectorEnablement, (tenant_id, connector_id),
            )
            if row is None:
                row = WorkflowConnectorEnablement(
                    tenant_id=tenant_id, connector_id=connector_id,
                )
                session.add(row)
            row.enabled = True
            row.credentials_ref = credentials_ref
            row.health = "unconfigured"
            row.updated_at = _utcnow()
            await session.commit()
            await session.refresh(row)
            return row

    async def disable(self, *, tenant_id: str, connector_id: str) -> bool:
        async with self._sf() as session:
            row = await session.get(
                WorkflowConnectorEnablement, (tenant_id, connector_id),
            )
            if row is None:
                return False
            row.enabled = False
            row.updated_at = _utcnow()
            await session.commit()
            return True

    async def get(
        self, *, tenant_id: str, connector_id: str,
    ) -> WorkflowConnectorEnablement | None:
        async with self._sf() as session:
            return await session.get(
                WorkflowConnectorEnablement, (tenant_id, connector_id),
            )

    async def list_for_tenant(self, *, tenant_id: str) -> list[WorkflowConnectorEnablement]:
        async with self._sf() as session:
            result = await session.execute(
                select(WorkflowConnectorEnablement).where(
                    WorkflowConnectorEnablement.tenant_id == tenant_id,
                )
            )
            return list(result.scalars().all())

    async def set_health(
        self, *, tenant_id: str, connector_id: str, status: str,
    ) -> WorkflowConnectorEnablement | None:
        if status not in {"ok", "unconfigured", "failed"}:
            raise ValueError(f"invalid health status: {status}")
        async with self._sf() as session:
            row = await session.get(
                WorkflowConnectorEnablement, (tenant_id, connector_id),
            )
            if row is None:
                return None
            row.health = status
            await session.commit()
            await session.refresh(row)
            return row
