"""Runtime HTTP router.

Endpoints:

* ``POST /instances`` — create a new instance from ``def_key`` (+ optional
  ``def_version`` and ``initial_context``). Returns the persisted
  snapshot.
* ``POST /instances/{id}/events`` — fire ``event`` (with optional
  ``payload``) against the instance. Returns the new snapshot + a
  summary of audit + outbox effects emitted.
* ``GET /instances/{id}`` — read the current snapshot.

Mutation endpoints honour CSRF when ``require_csrf=True`` is passed to
the builder.
"""

from __future__ import annotations

import copy
import hashlib
import asyncio
import json
from typing import Annotated, Any, Sequence

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from flowforge.dsl import WorkflowDef
from flowforge.engine import Instance, fire as engine_fire, new_instance
from flowforge.engine.request import FireRequest, fire_request
from flowforge.ports.types import Principal

from .auth import (
	PrincipalExtractor,
	TenantResolver,
	csrf_protect,
	resolve_principal_extractor,
	resolve_tenant_resolver,
)
from .protocols import OptimisticSnapshotStore, RuntimeUnitOfWork
from .registry import (
	IdempotencyStore,
	InstanceStore,
	WorkflowDefRegistry,
	get_idempotency_store,
	get_instance_store,
	get_registry,
)
from .ws import WorkflowEventsHub, get_events_hub


_RUNTIME_MUTATION_DESCRIPTION = (
	"Runtime mutation endpoint. Hosts must mount this router with a "
	"PrincipalExtractor for authentication and a TenantResolver that resolves "
	"tenant_id from trusted host context; tenant_id in JSON bodies is ignored. "
	"Clients must send Idempotency-Key on each write. When require_csrf=True, "
	"clients must also mirror the flowforge_csrf cookie in X-CSRF-Token."
)

_IDEMPOTENCY_HEADER = Header(
	alias="Idempotency-Key",
	description=(
		"Required per-write idempotency key. Generate one key per user action "
		"and reuse it only for retries of the same request."
	),
)


async def _fire_with_unit_of_work(
	*,
	wd: WorkflowDef,
	instance: Instance,
	event: str,
	payload: dict[str, Any] | None,
	principal: Principal,
	tenant_id: str,
	idempotency_key: str,
	store: Any,
) -> Any:
	"""Run ``fire_request`` + ``store.put`` as a single unit of work.

	E-41 / FA-05: pre-fix, ``engine_fire`` mutated *instance* in place and
	then a separate ``store.put`` ran independently.  If ``store.put``
	raised (DB down, optimistic-lock conflict, anything), the in-memory
	object had already advanced — a retry would start from the wrong
	state.  This helper deep-copies the pre-fire snapshot, runs both
	calls, and on a put failure rolls *instance* back so the caller's
	view matches reality.

	The deep-copy is the price of the rollback contract for an in-memory
	store; production stores can implement ``RuntimeUnitOfWork`` to run
	the fire and persistence path atomically.
	"""
	if isinstance(store, RuntimeUnitOfWork):
		return await store.fire_and_commit(
			wd=wd,
			instance=instance,
			event=event,
			payload=payload,
			principal=principal,
			tenant_id=tenant_id,
		)

	pre_fire_snapshot = copy.deepcopy(instance)
	expected_seq = len(pre_fire_snapshot.history)
	result = await fire_request(
		wd,
		instance,
		FireRequest(
			event=event,
			tenant_id=tenant_id,
			idempotency_key=idempotency_key,
			payload=payload,
			principal=principal,
		),
	)
	try:
		if isinstance(store, OptimisticSnapshotStore):
			await store.compare_and_put(instance, expected_seq=expected_seq)
		elif isinstance(store, InstanceStore):
			await store.put(instance, tenant_id=tenant_id)
		else:
			await store.put(instance)
	except Exception:
		# Restore in-memory instance fields from the snapshot so the
		# caller's reference no longer reflects an advanced state we
		# could not persist.  ``Instance`` is a dataclass-like object;
		# copying ``__dict__`` covers state, history, context, saga,
		# created_entities without naming each field.
		instance.__dict__.update(pre_fire_snapshot.__dict__)
		raise
	return result


class CreateInstanceRequest(BaseModel):
	model_config = ConfigDict(
		extra="forbid",
		json_schema_extra={
			"examples": [
				{
					"def_key": "demo_claim",
					"def_version": "1.0.0",
					"initial_context": {"source": "portal"},
					"instance_id": "claim-123",
				}
			]
		},
	)

	def_key: str
	def_version: str | None = None
	initial_context: dict[str, Any] | None = None
	tenant_id: str | None = None
	instance_id: str | None = None


class FireEventRequest(BaseModel):
	model_config = ConfigDict(
		extra="forbid",
		json_schema_extra={
			"examples": [
				{
					"event": "submit",
					"payload": {"comment": "ready for review"},
				}
			]
		},
	)

	event: str
	payload: dict[str, Any] | None = None
	tenant_id: str | None = None


class InstanceView(BaseModel):
	model_config = ConfigDict(extra="forbid")

	id: str
	def_key: str
	def_version: str
	state: str
	context: dict[str, Any]
	history: list[str]
	saga: list[dict[str, Any]]
	created_entities: list[tuple[str, dict[str, Any]]]


class FireBlockedView(BaseModel):
	model_config = ConfigDict(extra="forbid")

	reason: str
	event: str
	state: str
	available_events: list[str] = []
	gate_denials: list[dict[str, Any]] = []


class NextTransitionView(BaseModel):
	model_config = ConfigDict(extra="forbid")

	id: str
	event: str
	from_state: str
	to_state: str
	gates: list[dict[str, Any]] = []


class NextEventsView(BaseModel):
	model_config = ConfigDict(extra="forbid")

	instance_id: str
	state: str
	terminal: bool
	available_events: list[str]
	transitions: list[NextTransitionView]


class FireResultView(BaseModel):
	model_config = ConfigDict(extra="forbid")

	instance: InstanceView
	matched_transition_id: str | None
	new_state: str
	terminal: bool
	audit_event_kinds: list[str]
	outbox_kinds: list[str]
	blocked: FireBlockedView | None = None


def _to_view(instance: Instance) -> InstanceView:
	return InstanceView(
		id=instance.id,
		def_key=instance.def_key,
		def_version=instance.def_version,
		state=instance.state,
		context=dict(instance.context),
		history=list(instance.history),
		saga=list(instance.saga),
		created_entities=list(instance.created_entities),
	)


def instance_event_seq(instance: Instance) -> int:
	"""Monotonic per-instance sequence derived from the append-only history.

	A resuming client stores this value and reconnects with ``since_seq``;
	the stream then drops every snapshot whose seq is at or below it.
	"""
	return len(instance.history)


def is_terminal_instance_state(
	inst_state: str, def_key: str, def_ver: str, registry: WorkflowDefRegistry,
) -> bool:
	"""True when *inst_state* is terminal in the deployed definition."""
	wd = registry.get(def_key, def_ver)
	if wd is None:  # pragma: no cover - registry is populated at boot
		return str(inst_state).startswith("terminal_")
	terminal_names = {s.name for s in wd.states if str(s.kind).startswith("terminal")}
	return inst_state in terminal_names or str(inst_state).startswith("terminal_")


async def instance_event_frames(
	*,
	instance_id: str,
	tenant_id: str,
	store: InstanceStore,
	registry: WorkflowDefRegistry,
	since_seq: int = 0,
	poll_interval: float = 1.0,
	max_polls: int | None = None,
):
	"""Yield SSE frames for snapshots with ``seq > since_seq`` (U5-4).

	Kept at module level so the resync filter can be tested without an HTTP
	stream: replaying an old snapshot must never emit a duplicate frame.
	"""
	last: str | None = None
	polls = 0
	while max_polls is None or polls < max_polls:
		polls += 1
		inst = await store.get_for_tenant(instance_id, tenant_id=tenant_id)
		if inst is None:
			return
		seq = instance_event_seq(inst)
		view = _to_view(inst).model_dump(mode="json")
		payload = json.dumps({**view, "seq": seq}, separators=(",", ":"))
		if payload != last:
			last = payload
			if seq > since_seq:
				yield f"event: instance\ndata: {payload}\n\n"
			if is_terminal_instance_state(inst.state, inst.def_key, inst.def_version, registry):
				return
		await asyncio.sleep(poll_interval)


def _fingerprint_request(*, method: str, path: str, body: BaseModel) -> str:
	canonical = json.dumps(
		{
			"body": body.model_dump(mode="json", exclude_none=True),
			"method": method.upper(),
			"path": path,
		},
		sort_keys=True,
		separators=(",", ":"),
	)
	return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _require_idempotency_key(idempotency_key: str | None) -> str:
	if idempotency_key is None or not idempotency_key.strip():
		raise HTTPException(
			status_code=status.HTTP_400_BAD_REQUEST,
			detail="Idempotency-Key header is required",
		)
	return idempotency_key.strip()


def build_runtime_router(
	*,
	principal_extractor: PrincipalExtractor | None = None,
	tenant_resolver: TenantResolver | None = None,
	tags: Sequence[str] | None = None,
	require_csrf: bool = False,
	allow_test_defaults: bool = False,
) -> APIRouter:
	"""Construct the runtime router.

	When ``require_csrf=True``, mutation endpoints add the
	:func:`flowforge_fastapi.auth.csrf_protect` dependency so the host
	can reuse one CSRF model across designer + runtime.
	"""

	extractor = resolve_principal_extractor(
		principal_extractor,
		allow_test_defaults=allow_test_defaults,
		surface="build_runtime_router",
	)
	resolved_tenant = resolve_tenant_resolver(
		tenant_resolver,
		allow_test_defaults=allow_test_defaults,
		surface="build_runtime_router",
	)
	router_tags: list[str | Any] = list(tags) if tags else ["flowforge-runtime"]
	router = APIRouter(tags=router_tags)

	async def _principal(req_principal: Principal = Depends(extractor)) -> Principal:
		return req_principal

	async def _tenant_id(
		request: Request,
		principal: Principal = Depends(_principal),
	) -> str:
		tenant_id = await resolved_tenant(request, principal)
		if not tenant_id:
			raise HTTPException(
				status_code=status.HTTP_401_UNAUTHORIZED,
				detail="tenant resolution returned an empty tenant_id",
			)
		return tenant_id

	mutation_deps: list[Any] = []
	if require_csrf:
		mutation_deps.append(Depends(csrf_protect))

	@router.post(
		"/instances",
		response_model=InstanceView,
		status_code=status.HTTP_201_CREATED,
		dependencies=mutation_deps,
		description=_RUNTIME_MUTATION_DESCRIPTION,
	)
	async def create_instance(
		body: CreateInstanceRequest,
		request: Request,
		response: Response,
		idempotency_key: Annotated[str | None, _IDEMPOTENCY_HEADER] = None,
		registry: WorkflowDefRegistry = Depends(get_registry),
		store: InstanceStore = Depends(get_instance_store),
		idempotency: IdempotencyStore = Depends(get_idempotency_store),
		hub: WorkflowEventsHub = Depends(get_events_hub),
		principal: Principal = Depends(_principal),
		tenant_id: str = Depends(_tenant_id),
	) -> InstanceView:
		key = _require_idempotency_key(idempotency_key)
		fingerprint = _fingerprint_request(
			method=request.method,
			path=request.url.path,
			body=body,
		)
		try:
			wd = registry.get(body.def_key, body.def_version)
		except KeyError as exc:
			raise HTTPException(
				status_code=status.HTTP_404_NOT_FOUND,
				detail=str(exc),
			) from exc
		claim = await idempotency.claim(
			tenant_id=tenant_id,
			idempotency_key=key,
			request_fingerprint=fingerprint,
		)
		if claim.kind == "replay":
			response.headers["X-Idempotent-Replay"] = "1"
			response.status_code = claim.response_status or status.HTTP_201_CREATED
			return InstanceView.model_validate(claim.response_body or {})
		if claim.kind == "conflict":
			raise HTTPException(
				status_code=status.HTTP_409_CONFLICT,
				detail="Idempotency-Key is already in use for a different or in-flight request",
			)
		instance = new_instance(
			wd,
			instance_id=body.instance_id,
			initial_context=body.initial_context,
		)
		await store.create_instance(instance, workflow_def=wd, tenant_id=tenant_id)
		await hub.publish(
			{
				"type": "instance.created",
				"instance_id": instance.id,
				"def_key": instance.def_key,
				"def_version": instance.def_version,
				"state": instance.state,
				"actor_user_id": principal.user_id,
				"tenant_id": tenant_id,
			}
		)
		view = _to_view(instance)
		await idempotency.record(
			tenant_id=tenant_id,
			idempotency_key=key,
			request_fingerprint=fingerprint,
			response_status=status.HTTP_201_CREATED,
			response_body=view.model_dump(mode="json"),
		)
		return view

	@router.post(
		"/instances/{instance_id}/events",
		response_model=FireResultView,
		dependencies=mutation_deps,
		description=_RUNTIME_MUTATION_DESCRIPTION,
	)
	async def fire_event(
		instance_id: str,
		body: FireEventRequest,
		request: Request,
		response: Response,
		idempotency_key: Annotated[str | None, _IDEMPOTENCY_HEADER] = None,
		registry: WorkflowDefRegistry = Depends(get_registry),
		store: InstanceStore = Depends(get_instance_store),
		idempotency: IdempotencyStore = Depends(get_idempotency_store),
		hub: WorkflowEventsHub = Depends(get_events_hub),
		principal: Principal = Depends(_principal),
		tenant_id: str = Depends(_tenant_id),
	) -> FireResultView:
		key = _require_idempotency_key(idempotency_key)
		fingerprint = _fingerprint_request(
			method=request.method,
			path=request.url.path,
			body=body,
		)
		instance = await store.get_for_tenant(instance_id, tenant_id=tenant_id)
		if instance is None:
			raise HTTPException(
				status_code=status.HTTP_404_NOT_FOUND,
				detail=f"unknown instance: {instance_id}",
			)
		try:
			wd = registry.get(instance.def_key, instance.def_version)
		except KeyError as exc:
			raise HTTPException(
				status_code=status.HTTP_409_CONFLICT,
				detail=f"definition no longer registered: {exc}",
			) from exc

		claim = await idempotency.claim(
			tenant_id=tenant_id,
			idempotency_key=key,
			request_fingerprint=fingerprint,
		)
		if claim.kind == "replay":
			response.headers["X-Idempotent-Replay"] = "1"
			response.status_code = claim.response_status or status.HTTP_200_OK
			return FireResultView.model_validate(claim.response_body or {})
		if claim.kind == "conflict":
			raise HTTPException(
				status_code=status.HTTP_409_CONFLICT,
				detail="Idempotency-Key is already in use for a different or in-flight request",
			)

		prev_state = instance.state
		# E-41 / FA-05: engine_fire + store.put as one unit of work.
		# A failure in store.put rolls instance back to its pre-fire snapshot.
		result = await _fire_with_unit_of_work(
			wd=wd,
			instance=instance,
			event=body.event,
			payload=body.payload,
			principal=principal,
			tenant_id=tenant_id,
			idempotency_key=key,
			store=store,
		)

		if result.matched_transition_id is not None and result.new_state != prev_state:
			await hub.publish(
				{
					"type": "instance.state_changed",
					"instance_id": instance.id,
					"def_key": instance.def_key,
					"from_state": prev_state,
					"to_state": result.new_state,
					"event": body.event,
					"transition_id": result.matched_transition_id,
					"terminal": result.terminal,
					"seq": instance.seq,
					"actor_user_id": principal.user_id,
					"tenant_id": tenant_id,
				}
			)

		blocked = None
		if result.blocked is not None:
			blocked = FireBlockedView(
				reason=result.blocked.reason,
				event=result.blocked.event,
				state=result.blocked.state,
				available_events=list(result.blocked.available_events),
				gate_denials=list(result.blocked.gate_denials),
			)
		view = FireResultView(
			instance=_to_view(instance),
			matched_transition_id=result.matched_transition_id,
			new_state=result.new_state,
			terminal=result.terminal,
			audit_event_kinds=[e.kind for e in result.audit_events],
			outbox_kinds=[e.kind for e in result.outbox_envelopes],
			blocked=blocked,
		)
		await idempotency.record(
			tenant_id=tenant_id,
			idempotency_key=key,
			request_fingerprint=fingerprint,
			response_status=status.HTTP_200_OK,
			response_body=view.model_dump(mode="json"),
		)
		return view

	@router.get("/instances/{instance_id}", response_model=InstanceView)
	async def read_instance(
		instance_id: str,
		store: InstanceStore = Depends(get_instance_store),
		_: Principal = Depends(_principal),
		tenant_id: str = Depends(_tenant_id),
	) -> InstanceView:
		instance = await store.get_for_tenant(instance_id, tenant_id=tenant_id)
		if instance is None:
			raise HTTPException(
				status_code=status.HTTP_404_NOT_FOUND,
				detail=f"unknown instance: {instance_id}",
			)
		return _to_view(instance)

	@router.get("/instances/{instance_id}/events")
	async def stream_instance_events(
		instance_id: str,
		since_seq: Annotated[int, Query(ge=0)] = 0,
		store: InstanceStore = Depends(get_instance_store),
		registry: WorkflowDefRegistry = Depends(get_registry),
		_: Principal = Depends(_principal),
		tenant_id: str = Depends(_tenant_id),
	) -> StreamingResponse:
		"""SSE stream of instance snapshots with ``seq > since_seq`` (U5-4)."""
		instance = await store.get_for_tenant(instance_id, tenant_id=tenant_id)
		if instance is None:
			raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"unknown instance: {instance_id}")
		return StreamingResponse(
			instance_event_frames(
				instance_id=instance_id,
				tenant_id=tenant_id,
				store=store,
				registry=registry,
				since_seq=since_seq,
			),
			media_type="text/event-stream",
		)


	@router.get("/instances/{instance_id}/events/snapshot", response_model=InstanceView)
	async def instance_event_snapshot(
		instance_id: str,
		store: InstanceStore = Depends(get_instance_store),
		_: Principal = Depends(_principal),
		tenant_id: str = Depends(_tenant_id),
	) -> InstanceView:
		"""JSON projection/snapshot for consumers (non-SSE)."""
		instance = await store.get_for_tenant(instance_id, tenant_id=tenant_id)
		if instance is None:
			raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"unknown instance: {instance_id}")
		return _to_view(instance)

	@router.get("/instances/{instance_id}/next", response_model=NextEventsView)
	async def next_events(
		instance_id: str,
		store: InstanceStore = Depends(get_instance_store),
		registry: WorkflowDefRegistry = Depends(get_registry),
		_: Principal = Depends(_principal),
		tenant_id: str = Depends(_tenant_id),
	) -> NextEventsView:
		instance = await store.get_for_tenant(instance_id, tenant_id=tenant_id)
		if instance is None:
			raise HTTPException(
				status_code=status.HTTP_404_NOT_FOUND,
				detail=f"unknown instance: {instance_id}",
			)
		defn = registry.get(instance.def_key, instance.def_version)
		if defn is None:
			raise HTTPException(  # pragma: no cover
				status_code=status.HTTP_404_NOT_FOUND,
				detail=f"workflow def not found: {instance.def_key}",
			)
		transitions = [t for t in defn.transitions if t.from_state == instance.state]
		available = sorted({t.event for t in transitions})
		terminal_names = {s.name for s in defn.states if str(s.kind).startswith("terminal")}
		terminal = instance.state in terminal_names or instance.state.startswith("terminal_")
		return NextEventsView(
			instance_id=instance.id,
			state=instance.state,
			terminal=terminal,
			available_events=available,
			transitions=[
				NextTransitionView(
					id=t.id,
					event=t.event,
					from_state=t.from_state,
					to_state=t.to_state,
					gates=[g.model_dump(mode="json", exclude_none=True) for g in (t.gates or [])],
				)
				for t in transitions
			],
		)

	return router


__all__ = [
	"CreateInstanceRequest",
	"FireEventRequest",
	"FireResultView",
	"InstanceView",
	"NextEventsView",
	"NextTransitionView",
	"build_runtime_router",
]
