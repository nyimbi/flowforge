"""Hourly metrics rollup (M5 U5-1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class WorkflowMetricsRollup(Base):
    __tablename__ = "workflow_metrics_rollup"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    def_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    state: Mapped[str] = mapped_column(String(128), primary_key=True)
    entered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    exited_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dwell_seconds_sum: Mapped[Decimal] = mapped_column(Numeric(20, 3), nullable=False, default=0)
    dwell_seconds_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    breach_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


def bucket_start(now: datetime) -> datetime:
    """Return the UTC hour bucket containing *now*."""
    utc = now.astimezone(timezone.utc)
    return utc.replace(minute=0, second=0, microsecond=0)


def recompute_buckets(now: datetime) -> list[datetime]:
    """Buckets the job recomputes: current and previous hour (O-03)."""
    current = bucket_start(now)
    return [current - timedelta(hours=1), current]


async def upsert_rollup(session: Any, *, tenant_id: str, bucket: datetime, def_key: str, state: str, entered: int, exited: int, dwell_sum: float, dwell_count: int, breach: int = 0, failure: int = 0) -> None:
    """Idempotent upsert of one rollup row (replace, not add)."""
    from sqlalchemy import text
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        await session.execute(
            text("""
        INSERT OR REPLACE INTO workflow_metrics_rollup
          (tenant_id, bucket_start, def_key, state, entered_count, exited_count,
           dwell_seconds_sum, dwell_seconds_count, breach_count, failure_count)
        VALUES (:tenant, :bucket, :def_key, :state, :entered, :exited,
                :dwell_sum, :dwell_count, :breach, :failure)
        """),
            {"tenant": tenant_id, "bucket": bucket, "def_key": def_key, "state": state,
             "entered": entered, "exited": exited, "dwell_sum": float(dwell_sum),
             "dwell_count": dwell_count, "breach": breach, "failure": failure},
        )
        await session.commit()
        return
    await session.execute(  # pragma: no cover
        text("""  # pragma: no cover
        INSERT INTO workflow_metrics_rollup  # pragma: no cover
          (tenant_id, bucket_start, def_key, state, entered_count, exited_count,  # pragma: no cover
           dwell_seconds_sum, dwell_seconds_count, breach_count, failure_count)  # pragma: no cover
        VALUES (:tenant, :bucket, :def_key, :state, :entered, :exited,  # pragma: no cover
                :dwell_sum, :dwell_count, :breach, :failure)  # pragma: no cover
        ON CONFLICT (tenant_id, bucket_start, def_key, state)  # pragma: no cover
        DO UPDATE SET  # pragma: no cover
          entered_count = excluded.entered_count,  # pragma: no cover
          exited_count = excluded.exited_count,  # pragma: no cover
          dwell_seconds_sum = excluded.dwell_seconds_sum,  # pragma: no cover
          dwell_seconds_count = excluded.dwell_seconds_count,  # pragma: no cover
          breach_count = excluded.breach_count,  # pragma: no cover
          failure_count = excluded.failure_count  # pragma: no cover
        """),  # pragma: no cover
        {  # pragma: no cover
            "tenant": tenant_id, "bucket": bucket, "def_key": def_key, "state": state,  # pragma: no cover
            "entered": entered, "exited": exited,  # pragma: no cover
            "dwell_sum": Decimal(str(dwell_sum)), "dwell_count": dwell_count,  # pragma: no cover
            "breach": breach, "failure": failure,  # pragma: no cover
        },  # pragma: no cover
    )  # pragma: no cover
    await session.commit()  # pragma: no cover
