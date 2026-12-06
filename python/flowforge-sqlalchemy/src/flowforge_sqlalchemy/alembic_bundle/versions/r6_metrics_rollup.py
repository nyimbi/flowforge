"""flowforge r6: hourly metrics rollup table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from flowforge_sqlalchemy.base import UuidStr

revision = "r6_metrics_rollup"
down_revision = "r5_subworkflow_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_metrics_rollup",
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("def_key", sa.String(255), nullable=False),
        sa.Column("state", sa.String(128), nullable=False),
        sa.Column("entered_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("exited_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dwell_seconds_sum", sa.Numeric(20, 3), nullable=False, server_default="0"),
        sa.Column("dwell_seconds_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("breach_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("tenant_id", "bucket_start", "def_key", "state"),
    )


def downgrade() -> None:
    op.drop_table("workflow_metrics_rollup")
