"""flowforge-sqlalchemy — async SQLAlchemy 2.x storage adapter.

This package provides the durable storage layer for the flowforge engine:

* ORM models for the ten engine-managed tables
  (``workflow_definitions``, ``workflow_definition_versions``,
  ``workflow_instances``, ``workflow_instance_tokens``,
  ``workflow_events``, ``workflow_saga_steps``,
  ``workflow_instance_quarantine``, ``business_calendars``,
  ``pending_signals``, ``workflow_instance_snapshots``, ``outbox``).
* :class:`SqlAlchemySnapshotStore` — implements
  :class:`flowforge.engine.snapshots.SnapshotStore`.
* :class:`SagaQueries` — read helpers for the saga ledger.
* :class:`PgRlsBinder` — implements
  :class:`flowforge.ports.rls.RlsBinder` for PostgreSQL.
* An Alembic version bundle (``r1_initial``) that creates all tables and
  is dialect-aware (skips ``set_config()`` GUC plumbing on SQLite).

Hosts wire :class:`SqlAlchemySnapshotStore` into the engine via
``flowforge.config``; see ``README.md`` for an end-to-end example.
"""

from __future__ import annotations

from . import connector_enablement  # registers workflow_connector_enablement
from . import deployments  # registers workflow_deployments on Base.metadata
from . import rollup  # registers workflow_metrics_rollup on Base.metadata
from .deployments import (
	DeploymentRequest,
	PipelineStage,
	RolloutStatus,
	RolloutStrategy,
	SqlAlchemyDeploymentStore,
	WorkflowDeployment,
)
from .base import Base, metadata
from .entity_adapter import EntityNotFound, SqlAlchemyEntityAdapter
from .intelligence import (
	CaseEvent,
	ConformanceGap,
	KpiSpec,
	Variant,
	discover_variants,
	evaluate_kpi,
)
from .models import (
	BusinessCalendar,
	OutboxMessage,
	PendingSignal,
	WorkflowDefinition,
	WorkflowDefinitionVersion,
	WorkflowEvent,
	WorkflowInstance,
	WorkflowInstanceQuarantine,
	WorkflowInstanceSnapshot,
	WorkflowInstanceToken,
	WorkflowSagaStep,
)
from .rls_pg import PgRlsBinder
from .saga_queries import SagaConflict, SagaQueries, SagaTenantMismatch
from .snapshot_store import (
	SnapshotConflict,
	SnapshotTenantMismatch,
	SqlAlchemySnapshotStore,
)

__all__ = [
	"Base",
	"BusinessCalendar",
	"DeploymentRequest",
	"CaseEvent",
	"ConformanceGap",
	"EntityNotFound",
	"OutboxMessage",
	"PendingSignal",
	"KpiSpec",
	"PgRlsBinder",
	"PipelineStage",
	"RolloutStatus",
	"RolloutStrategy",
	"SagaConflict",
	"SagaQueries",
	"SagaTenantMismatch",
	"SnapshotConflict",
	"SnapshotTenantMismatch",
	"SqlAlchemyDeploymentStore",
	"Variant",
	"SqlAlchemyEntityAdapter",
	"SqlAlchemySnapshotStore",
	"WorkflowDefinition",
	"WorkflowDefinitionVersion",
	"WorkflowDeployment",
	"WorkflowEvent",
	"WorkflowInstance",
	"WorkflowInstanceQuarantine",
	"WorkflowInstanceSnapshot",
	"WorkflowInstanceToken",
	"WorkflowSagaStep",
	"discover_variants",
	"evaluate_kpi",
	"metadata",
]
