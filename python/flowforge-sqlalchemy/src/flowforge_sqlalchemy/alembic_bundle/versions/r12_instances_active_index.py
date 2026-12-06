"""flowforge r12: partial index for active-instance counts (P6 perf)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r12_instances_active_index"
down_revision = "r11_deployments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_instances_active", "workflow_instances", ["tenant_id"],
        unique=False, postgresql_where=sa.text("terminal = false"),
    )


def downgrade() -> None:
    op.drop_index("ix_instances_active", table_name="workflow_instances")
