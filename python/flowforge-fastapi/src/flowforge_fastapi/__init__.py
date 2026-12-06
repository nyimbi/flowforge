"""flowforge-fastapi — FastAPI HTTP/WS adapters.

Public surface:

* :func:`mount_routers` — attach designer + runtime + WS routers to an
  existing :class:`fastapi.FastAPI` app.
* :class:`WorkflowDefRegistry` — in-memory definition lookup; the
  routers consult this to resolve ``def_key`` lookups.
* :class:`InstanceStore` — engine snapshot store wrapping
  :class:`flowforge.engine.InMemorySnapshotStore` plus an instance/def
  index so the runtime router can ``GET /instances/{id}`` without
  re-deriving the def.
* :class:`WorkflowEventsHub` — pub/sub used by the WS endpoint.
* Auth helpers: :class:`PrincipalExtractor`,
  :class:`StaticPrincipalExtractor`, :class:`CookiePrincipalExtractor`,
  :func:`csrf_protect`.

The adapter does not own state — every port goes through
:mod:`flowforge.config`. Tests in this package run with
:func:`flowforge.config.reset_to_fakes` and ``httpx.ASGITransport``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any, Sequence

from .auth import (
	ConfigError,
	CookiePrincipalExtractor,
	PrincipalExtractor,
	StaticPrincipalExtractor,
	StaticTenantResolver,
	TenantResolver,
	WSPrincipalExtractor,
	csrf_cookie_name,
	csrf_header_name,
	csrf_protect,
	issue_csrf_token,
)
from .fanout import (
	NatsWorkflowEventsFanout,
	PostgresNotifyWorkflowEventsFanout,
	RedisWorkflowEventsFanout,
	WorkflowEventDeliver,
	WorkflowEventEnvelope,
	WorkflowEventsFanout,
)
from .registry import (
	FileWorkflowDefRegistry,
	IdempotencyClaim,
	IdempotencyStore,
	InstanceStore,
	WorkflowDefRegistry,
	get_idempotency_store,
	get_instance_store,
	get_registry,
	reset_state,
)
from .protocols import OptimisticSnapshotStore, RuntimeUnitOfWork
from .router_designer import build_designer_router
from .router_runtime import build_runtime_router
from .resync import ResyncStore, get_resync_store
from .ws import WorkflowEventsHub, build_ws_router, get_events_hub
from .tasks_router import build_tasks_router
from .ops_router import build_ops_router
from .tree_router import build_tree_router

__version__ = "0.5.0"


def _verify_deployed_definitions(
	registry: Any,
	expected_fingerprints: Mapping[str, str] | None,
) -> None:
	"""Validate every deployed definition and check it against its pinned fingerprint.

	A definition that is invalid, unpinned, or different from its pin stops
	startup. A pin with no deployed definition behind it also stops startup,
	since that usually means a definition was removed without updating the pins.
	"""
	from flowforge.compiler.validator import validate as _validate_def
	from flowforge.dsl import WorkflowDef
	from flowforge.dsl.fingerprint import definition_fingerprint

	deployed: dict[str, WorkflowDef] = {}
	for item in registry.list():
		wd = registry.get(item["key"], item["version"])
		deployed[f"{wd.key}@{wd.version}"] = wd

	for ident, wd in deployed.items():
		report = _validate_def(wd)
		if not report.ok:
			raise ConfigError(f"workflow definition {ident!r} invalid at startup: {report.errors}")
		if expected_fingerprints is None:
			continue
		pinned = expected_fingerprints.get(ident)
		if pinned is None:
			raise ConfigError(f"workflow definition {ident!r} is deployed but not pinned")
		actual = definition_fingerprint(wd)
		if actual != pinned:
			raise ConfigError(f"workflow definition {ident!r} drift: pinned {pinned}, deployed {actual}")

	if expected_fingerprints is not None:
		for ident in expected_fingerprints:
			if ident not in deployed:
				raise ConfigError(f"pinned workflow definition {ident!r} is not deployed")


def mount_routers(
	app,
	*,
	prefix: str = "",
	principal_extractor: "PrincipalExtractor | None" = None,
	tenant_resolver: "TenantResolver | None" = None,
	tags: "Sequence[str] | None" = None,
	require_csrf: bool = False,
	ws_allowed_origins: "Sequence[str] | None" = None,
	allow_test_defaults: bool = False,
	allow_inmemory_idempotency: bool = False,
	instance_store: "Any | None" = None,
	registry: "WorkflowDefRegistry | None" = None,
	idempotency_store: "Any | None" = None,
	ws_fanout: "WorkflowEventsFanout | None" = None,
	ws_max_queue_size: int = 256,
	verify_on_startup: bool = False,
	session_factory: Any | None = None,
	task_inbox: Any | None = None,
	ops_actions: Any | None = None,
	rbac_resolver: Any | None = None,
	ops_settings: Any | None = None,
	ops_audit: Any | None = None,
	ops_definitions: Any | None = None,
	expected_fingerprints: "Mapping[str, str] | None" = None,
) -> None:
	"""Attach designer + runtime + WS routers to *app*.

	Parameters mirror FastAPI conventions:

	* ``prefix`` — common path prefix; designer mounts under
	  ``{prefix}`` and runtime under ``{prefix}``; WS mounts at
	  ``{prefix}/ws``.
	* ``principal_extractor`` — pluggable identity. Required by default;
	  tests and demos may pass ``StaticPrincipalExtractor`` explicitly or
	  set ``allow_test_defaults=True``.
	* ``tenant_resolver`` — resolves tenant_id from trusted host context.
	  Runtime request bodies are not an authority source.
	* ``require_csrf`` — when True, mutating runtime endpoints require a
	  matching CSRF token (cookie + ``X-CSRF-Token`` header).
	* ``ws_allowed_origins`` — optional exact browser origins trusted for
	  WebSocket handshakes.  When unset, WebSocket handshakes with an
	  ``Origin`` header must be same-origin with the request host.
	* ``instance_store`` — optional durable snapshot store. When provided,
	  overrides the default :class:`InstanceStore` (in-memory) for this
	  app. Pass a :class:`flowforge_sqlalchemy.SqlAlchemySnapshotStore`
	  instance for production deployments. The object must implement
	  ``get()``, ``get_for_tenant()``, ``create_instance()``, and
	  ``put()``; ``fire_and_commit()`` and ``compare_and_put()`` are used
	  when present (duck-typed, not required).
	* ``registry`` — optional :class:`WorkflowDefRegistry`. When provided,
	  overrides the module-level singleton for this app so that multiple
	  FastAPI apps in the same process can hold independent definition
	  sets.
	* ``idempotency_store`` — optional runtime idempotency adapter. When
	  omitted, the app gets an isolated in-memory
	  :class:`IdempotencyStore`.
	* ``ws_fanout`` — optional broker bridge for multi-process WebSocket
	  fan-out. Use one of the dependency-free Redis, NATS, or Postgres
	  adapters, or pass a custom object implementing ``WorkflowEventsFanout``.
	* ``ws_max_queue_size`` — per-subscriber in-process queue size for the
	  app-scoped :class:`WorkflowEventsHub`.
	* ``verify_on_startup`` — when True, validate registered workflow
	  definitions at mount time and fail fast on errors.
	"""

	from fastapi import FastAPI

	if not isinstance(app, FastAPI):  # pragma: no cover - defensive only
		raise TypeError(f"mount_routers expects FastAPI; got {type(app).__name__}")

	designer = build_designer_router(
		principal_extractor=principal_extractor,
		tags=tags,
		allow_test_defaults=allow_test_defaults,
	)
	runtime = build_runtime_router(
		principal_extractor=principal_extractor,
		tenant_resolver=tenant_resolver,
		tags=tags,
		require_csrf=require_csrf,
		allow_test_defaults=allow_test_defaults,
	)
	ws = build_ws_router(
		principal_extractor=principal_extractor,
		allowed_origins=tuple(ws_allowed_origins) if ws_allowed_origins else None,
		allow_test_defaults=allow_test_defaults,
	)

	# E-41 / FA-04: hub is request-scoped at the app level.  Each
	# ``mount_routers`` call attaches a fresh :class:`WorkflowEventsHub`
	# to ``app.state`` and overrides the ``get_events_hub`` dependency
	# so two FastAPI apps in the same process never share subscribers.
	# Cross-test leak is structurally impossible.
	app_hub = WorkflowEventsHub(max_queue_size=ws_max_queue_size, fanout=ws_fanout)
	app.state.flowforge_events_hub = app_hub
	app.dependency_overrides[get_events_hub] = lambda: app_hub
	app_resync_store = ResyncStore()
	app.state.flowforge_resync_store = app_resync_store
	app.dependency_overrides[get_resync_store] = lambda: app_resync_store
	if ws_fanout is not None:
		add_event_handler = getattr(app, "add_event_handler")  # pragma: no cover
		add_event_handler("startup", app_hub.start_fanout)  # pragma: no cover
		add_event_handler("shutdown", app_hub.stop_fanout)  # pragma: no cover
	app_idempotency = (
		idempotency_store if idempotency_store is not None else IdempotencyStore()
	)
	# P1-6/P2-12: enforce durable shared idempotency for prod/multi-worker mounts.
	# Default is fail-closed for non-test mounts; single-process dev/test must opt in.
	require_durable = (
		os.environ.get("FLOWFORGE_REQUIRE_DURABLE_STORES") == "1"
		or os.environ.get("FLOWFORGE_MULTIWORKER") == "1"
		or not allow_test_defaults
	)
	# Auto-wire durable SQLAlchemy store when DB config is available.
	if (  # pragma: no cover (env/DB-dependent wiring)
		require_durable
		and not getattr(app_idempotency, "durable", False)
		and idempotency_store is None
		and not allow_inmemory_idempotency
	):
		db_url = os.environ.get("FLOWFORGE_DATABASE_URL")
		if db_url:
			try:
				from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
				from flowforge_sqlalchemy.idempotency_store import SqlAlchemyIdempotencyStore
				engine = create_async_engine(db_url)
				sf = async_sessionmaker(engine, expire_on_commit=False)
				app_idempotency = SqlAlchemyIdempotencyStore(sf)
			except Exception as exc:
				import logging
				logging.getLogger(__name__).debug("durable idempotency auto-wire failed: %s", exc)
	if require_durable and not getattr(app_idempotency, "durable", False) and not allow_inmemory_idempotency:
		raise ConfigError(
			"idempotency_store is process-local (durable=False); "
			"provide a shared durable store or set allow_inmemory_idempotency=True "
			"only for single-process dev/test use"
		)
	if rbac_resolver is not None and hasattr(rbac_resolver, "register_permission"):
		from .roles import register_roles

		async def _register_roles() -> None:
			await register_roles(rbac_resolver)

		app.router.on_startup.append(_register_roles)
	app.state.flowforge_idempotency_store = app_idempotency
	app.dependency_overrides[get_idempotency_store] = lambda: app_idempotency

	# DI injection for durable stores. When provided, override the module-level
	# in-memory singletons so every request handled by this app uses the
	# injected implementation. This is the correct production path for hosts
	# that back instances with flowforge-sqlalchemy or a custom adapter.
	# The closures capture the injected objects by reference — consistent with
	# how get_events_hub is overridden above.
	if instance_store is not None:
		_injected_store = instance_store  # pragma: no cover
		app.dependency_overrides[get_instance_store] = lambda: _injected_store  # pragma: no cover
	if registry is not None:
		_injected_registry = registry  # pragma: no cover
		app.dependency_overrides[get_registry] = lambda: _injected_registry  # pragma: no cover

	if verify_on_startup or expected_fingerprints is not None:
		from flowforge.expr.parity import verify_expression_parity

		verify_expression_parity()
		_verify_deployed_definitions(registry or get_registry(), expected_fingerprints)

	app.include_router(designer, prefix=prefix)
	app.include_router(runtime, prefix=prefix)
	app.include_router(ws, prefix=prefix)
	app.include_router(build_tasks_router(
		inbox=task_inbox,
		principal_extractor=principal_extractor,
		allow_test_defaults=allow_test_defaults,
	), prefix=prefix)
	app.include_router(build_ops_router(
		instance_store=instance_store, session_factory=session_factory,
		actions=ops_actions, rbac=rbac_resolver,
		settings=ops_settings, audit=ops_audit,
		idempotency=app_idempotency, hub=app_hub,
		definitions=ops_definitions, escalation_registry=registry,
		tenant_id="default",
	), prefix=prefix)
	app.include_router(build_tree_router(
		session_factory=session_factory,
		principal_extractor=principal_extractor,
		tenant_resolver=tenant_resolver,
		allow_test_defaults=allow_test_defaults,
	), prefix=prefix)


__all__ = [
	"ConfigError",
	"CookiePrincipalExtractor",
	"FileWorkflowDefRegistry",
	"IdempotencyClaim",
	"IdempotencyStore",
	"InstanceStore",
	"NatsWorkflowEventsFanout",
	"OptimisticSnapshotStore",
	"PostgresNotifyWorkflowEventsFanout",
	"PrincipalExtractor",
	"RedisWorkflowEventsFanout",
	"RuntimeUnitOfWork",
	"StaticPrincipalExtractor",
	"StaticTenantResolver",
	"TenantResolver",
	"WorkflowEventDeliver",
	"WorkflowEventEnvelope",
	"WSPrincipalExtractor",
	"WorkflowDefRegistry",
	"WorkflowEventsHub",
	"WorkflowEventsFanout",
	"__version__",
	"build_designer_router",
	"build_runtime_router",
	"build_ws_router",
	"csrf_cookie_name",
	"csrf_header_name",
	"csrf_protect",
	"get_events_hub",
	"get_idempotency_store",
	"get_instance_store",
	"get_registry",
	"issue_csrf_token",
	"mount_routers",
	"reset_state",
]
