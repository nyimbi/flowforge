"""flowforge r15: saved report views (U35)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r15_saved_views"
down_revision = "r14_research_sus"
branch_labels = None
depends_on = None

ALLOWED_KEYS = {"state", "def_key", "since", "until", "metric"}


def upgrade() -> None:
    op.create_table(
        "workflow_saved_views",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("view_id", sa.String(128), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("query_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workflow_saved_views")
