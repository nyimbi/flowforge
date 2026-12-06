"""flowforge r9: sub-workflow link closed_at (U3-5 close policies)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r9_subworkflow_closed_at"
down_revision = "r8_outbox_dedupe"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_instance_links",
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workflow_instance_links", "closed_at")
