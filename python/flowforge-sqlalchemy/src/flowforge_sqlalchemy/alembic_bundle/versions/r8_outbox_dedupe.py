"""flowforge r8: unique outbox dedupe key (prevents double dispatch)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "r8_outbox_dedupe"
down_revision = "r7_ai_calls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_outbox_dedupe_key", "outbox", ["dedupe_key"],
        unique=True, postgresql_where=sa.text("dedupe_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_outbox_dedupe_key", table_name="outbox")
