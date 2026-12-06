"""flowforge r4: human task tables.

Revision ID: r4_human_tasks
Revises: r3_scheduler_timers
Create Date: 2026-06-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from flowforge_sqlalchemy.base import UuidStr, JsonB

revision = "r4_human_tasks"
down_revision = "r3_scheduler_timers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "human_tasks",
        sa.Column("id", UuidStr(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("instance_id", UuidStr(), nullable=False),
        sa.Column("state", sa.String(128), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("assignee_id", sa.String(128), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("form_spec_id", sa.String(128), nullable=True),
        sa.Column("allowed_events", JsonB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("candidate_ids", JsonB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("candidates_truncated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("form_values", JsonB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.String(128), nullable=True),
        sa.Column("completion_event", sa.String(128), nullable=True),
        sa.Column("completion_payload", JsonB(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_unique_constraint(
        "uq_human_task_instance_state_seq", "human_tasks",
        ["instance_id", "state", "seq"],
    )
    op.create_check_constraint(
        "ck_human_task_priority", "human_tasks", "priority between -10 and 10"
    )
    op.create_check_constraint(
        "ck_human_task_status", "human_tasks",
        "status in ('open','claimed','completed','cancelled')",
    )
    op.create_index("ix_human_tasks_inbox", "human_tasks", ["tenant_id", "status", "due_at", "id"])
    op.create_index("ix_human_tasks_assignee", "human_tasks", ["tenant_id", "assignee_id", "status"])
    op.create_index("ix_human_tasks_tenant", "human_tasks", ["tenant_id"])
    op.create_index("ix_human_tasks_instance", "human_tasks", ["instance_id"])
    op.create_index("ix_human_tasks_status", "human_tasks", ["status"])

    op.create_table(
        "human_task_candidates",
        sa.Column("id", UuidStr(), primary_key=True),
        sa.Column("task_id", UuidStr(), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("principal_id", sa.String(128), nullable=False),
    )
    op.create_unique_constraint(
        "uq_htc_task_principal", "human_task_candidates", ["task_id", "principal_id"]
    )
    op.create_foreign_key(
        "fk_htc_task", "human_task_candidates", "human_tasks", ["task_id"], ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_htc_task", "human_task_candidates", ["task_id"])
    op.create_index("ix_candidates_principal", "human_task_candidates", ["tenant_id", "principal_id"])

    op.create_table(
        "human_task_delegations",
        sa.Column("id", UuidStr(), primary_key=True),
        sa.Column("task_id", UuidStr(), nullable=False),
        sa.Column("from_principal_id", sa.String(128), nullable=False),
        sa.Column("to_principal_id", sa.String(128), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.String(128), nullable=True),
        sa.Column("completion_event", sa.String(128), nullable=True),
        sa.Column("completion_payload", JsonB(), nullable=True),
    )
    op.create_index("ix_htd_task", "human_task_delegations", ["task_id"])


def downgrade() -> None:
    op.drop_table("human_task_delegations")
    op.drop_table("human_task_candidates")
    op.drop_table("human_tasks")
