"""flowforge r7: ai_calls recording table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from flowforge_sqlalchemy.base import UuidStr

revision = "r7_ai_calls"
down_revision = "r6_metrics_rollup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_calls",
        sa.Column("id", UuidStr(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("instance_id", UuidStr(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(128), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(64), nullable=True),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("rendered_prompt", sa.Text(), nullable=True),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('succeeded','failed','refused','in_progress')", name="ck_ai_calls_status"),
        sa.UniqueConstraint("instance_id", "state", "seq", name="uq_ai_calls_key"),
    )
    op.create_index("ix_ai_calls_budget", "ai_calls", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_table("ai_calls")
