"""flowforge r13: per-tenant connector enablement (U10)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r13_connector_enablement"
down_revision = "r12_instances_active_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_connector_enablement",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("connector_id", sa.String(128), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("credentials_ref", sa.String(255), nullable=True),
        sa.Column("health", sa.String(32), nullable=False, server_default="unconfigured"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workflow_connector_enablement")
