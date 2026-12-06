"""flowforge r11: workflow deployment rollouts (P1 deployment lifecycle)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from flowforge_sqlalchemy.base import UuidStr

revision = "r11_deployments"
down_revision = "r10_outbox_updated_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_deployments",
        sa.Column("id", UuidStr(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("def_key", sa.String(255), nullable=False),
        sa.Column("blue_version", sa.String(64), nullable=False),
        sa.Column("green_version", sa.String(64), nullable=False),
        sa.Column("strategy", sa.String(24), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="prepared"),
        sa.Column("stage", sa.String(24), nullable=False, server_default="validate"),
        sa.Column("canary_percentage", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("requested_by", sa.String(128), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_deployments_tenant_id"),
    )
    op.create_index(
        "ix_workflow_deployments_key", "workflow_deployments",
        ["tenant_id", "def_key", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_deployments_key", table_name="workflow_deployments")
    op.drop_table("workflow_deployments")
