"""flowforge r17: host-editable i18n catalog (U39)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r17_i18n_catalog"
down_revision = "r16_key_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "i18n_catalog",
        sa.Column("tenant_id", sa.String(64), primary_key=True),
        sa.Column("lang", sa.String(8), primary_key=True),
        sa.Column("key", sa.String(255), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("i18n_catalog")
