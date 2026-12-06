"""ORM models for M7 recorded AI calls (r7)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JsonB, UuidStr


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AiCall(Base):
    __tablename__ = "ai_calls"
    __table_args__ = (
        CheckConstraint("status IN ('succeeded','failed','refused','in_progress')", name="ck_ai_calls_status"),
        UniqueConstraint("instance_id", "state", "seq", name="uq_ai_calls_key"),
    )

    id: Mapped[str] = mapped_column(UuidStr(), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    instance_id: Mapped[str] = mapped_column(UuidStr(), nullable=False, index=True, default="")
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    state: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="succeeded")
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rendered_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    output: Mapped[dict[str, Any] | None] = mapped_column(JsonB(), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=Decimal("0"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def output_text(self) -> str:
        """Back-compat view of the stored output text."""
        if isinstance(self.output, dict):
            return str(self.output.get("text", ""))
        return ""

    @output_text.setter
    def output_text(self, value: str) -> None:
        self.output = {"text": value}
