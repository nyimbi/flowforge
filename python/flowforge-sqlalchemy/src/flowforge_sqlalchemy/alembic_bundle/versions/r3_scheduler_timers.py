"""flowforge r3: scheduler, timer, and escalation-run tables.

Revision ID: r3_scheduler_timers
Revises: r2_workflow_tasks
Create Date: 2026-06-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from flowforge_sqlalchemy.base import UuidStr, JsonB

revision = "r3_scheduler_timers"
down_revision = "r2_workflow_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
	op.create_table(
		"workflow_schedules",
		sa.Column("id", UuidStr(), primary_key=True),
		sa.Column("tenant_id", sa.String(64), nullable=False),
		sa.Column("def_key", sa.String(255), nullable=False),
		sa.Column("trigger_id", sa.String(128), nullable=False),
		sa.Column("kind", sa.String(16), nullable=False),
		sa.Column("spec", JsonB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
		sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
		sa.Column("next_fire_at", sa.DateTime(timezone=True), nullable=False),
		sa.Column("last_fired_at", sa.DateTime(timezone=True), nullable=True),
		sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
		sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
		sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
	)
	op.create_index("ix_schedules_tenant", "workflow_schedules", ["tenant_id"])
	op.create_index("ix_schedules_def_key", "workflow_schedules", ["def_key"])
	op.create_unique_constraint("uq_schedules_key", "workflow_schedules", ["tenant_id", "def_key", "trigger_id"])
	op.create_index("ix_schedules_due", "workflow_schedules", ["enabled", "next_fire_at"])

	op.create_table(
		"workflow_timers",
		sa.Column("id", UuidStr(), primary_key=True),
		sa.Column("tenant_id", sa.String(64), nullable=False),
		sa.Column("instance_id", UuidStr(), nullable=False),
		sa.Column("state", sa.String(128), nullable=False),
		sa.Column("seq", sa.Integer(), nullable=False),
		sa.Column("kind", sa.String(32), nullable=False),
		sa.Column("event", sa.String(128), nullable=False),
		sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
		sa.Column("remaining_seconds", sa.Integer(), nullable=True),
		sa.Column("clock", sa.String(16), nullable=False, server_default="calendar"),
		sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
		sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
		sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
	)
	op.create_index("ix_timers_tenant", "workflow_timers", ["tenant_id"])
	op.create_index("ix_timers_instance", "workflow_timers", ["instance_id"])
	op.create_unique_constraint("uq_timers_key", "workflow_timers", ["instance_id", "state", "kind", "seq"])
	op.create_index("ix_timers_due", "workflow_timers", ["status", "due_at"])

	op.create_table(
		"workflow_escalation_runs",
		sa.Column("id", UuidStr(), primary_key=True),
		sa.Column("tenant_id", sa.String(64), nullable=False),
		sa.Column("instance_id", UuidStr(), nullable=False),
		sa.Column("state", sa.String(128), nullable=False),
		sa.Column("seq", sa.Integer(), nullable=False),
		sa.Column("escalation_id", sa.String(128), nullable=False),
		sa.Column("run_no", sa.Integer(), nullable=False),
		sa.Column("fired_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
	)
	op.create_unique_constraint("uq_escalation_runs_key", "workflow_escalation_runs", ["instance_id", "state", "seq", "escalation_id", "run_no"])

	op.create_table(
		"workflow_schedule_fires",
		sa.Column("id", UuidStr(), primary_key=True),
		sa.Column("schedule_id", UuidStr(), nullable=False),
		sa.Column("fire_at", sa.DateTime(timezone=True), nullable=False),
		sa.Column("instance_id", UuidStr(), nullable=True),
		sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
	)
	op.create_unique_constraint("uq_schedule_fires_key", "workflow_schedule_fires", ["schedule_id", "fire_at"])
	op.create_foreign_key("fk_schedule_fires_schedule", "workflow_schedule_fires", "workflow_schedules", ["schedule_id"], ["id"])


def downgrade() -> None:
	op.drop_table("workflow_schedule_fires")
	op.drop_table("workflow_escalation_runs")
	op.drop_table("workflow_timers")
	op.drop_table("workflow_schedules")
