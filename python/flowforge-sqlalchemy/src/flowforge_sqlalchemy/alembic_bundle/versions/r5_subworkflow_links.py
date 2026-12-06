"""flowforge r5: sub-workflow links table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from flowforge_sqlalchemy.base import UuidStr

revision = "r5_subworkflow_links"
down_revision = "r4_human_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_instance_links",
        sa.Column("id", UuidStr(), primary_key=True),
        sa.Column("parent_instance_id", UuidStr(), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("child_instance_id", UuidStr(), nullable=False),
        sa.Column("state", sa.String(128), nullable=False, server_default=""),
        sa.Column("parent_def_key", sa.String(255), nullable=False),
        sa.Column("child_def_key", sa.String(255), nullable=False),
        sa.Column("child_def_version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="running"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_wil_parent", "workflow_instance_links", ["parent_instance_id"])
    op.create_index("ix_wil_child", "workflow_instance_links", ["child_instance_id"])
    # One running child per (parent instance, parent state) (decision W-02).
    op.create_index(
        "uq_wil_one_running", "workflow_instance_links",
        ["parent_instance_id", "state"], unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_table("workflow_instance_links")
