"""flowforge r10: outbox updated_at for ops retry staleness (U5-5)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r10_outbox_updated_at"
down_revision = "r9_subworkflow_closed_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "outbox",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True,
                   server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.execute(sa.text("UPDATE outbox SET updated_at = created_at WHERE updated_at IS NULL"))
    op.alter_column("outbox", "updated_at", nullable=False)


def downgrade() -> None:
    op.drop_column("outbox", "updated_at")
