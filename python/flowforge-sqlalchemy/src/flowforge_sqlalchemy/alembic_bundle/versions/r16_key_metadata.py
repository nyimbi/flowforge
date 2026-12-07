"""flowforge r16: signing key metadata (U36)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r16_key_metadata"
down_revision = "r15_saved_views"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_signing_keys",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("key_id", sa.String(128), primary_key=True),
        sa.Column("algorithm", sa.String(32), nullable=False),
        sa.Column("public_key_pem", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workflow_signing_keys")
