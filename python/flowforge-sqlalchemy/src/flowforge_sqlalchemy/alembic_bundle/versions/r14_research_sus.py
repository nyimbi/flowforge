"""flowforge r14: consented SUS scores (U16)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r14_research_sus"
down_revision = "r13_connector_enablement"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_research_sus",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("surface", sa.String(64), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("grade", sa.String(4), nullable=False),
        sa.Column("consent", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workflow_research_sus")
