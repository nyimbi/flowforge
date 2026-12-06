"""Designer-side HTTP router.

Endpoints:

* ``GET /defs`` — list registered workflow definitions.
* ``GET /defs/{key}`` — fetch one (optionally pinned to a version).
* ``POST /defs/validate`` — run :func:`flowforge.compiler.validate` on a
  posted definition; returns the structured report.
* ``GET /catalog`` — :func:`flowforge.compiler.build_catalog` over all
  registered defs.

These endpoints are READ-only with respect to the engine; they exist so
a designer UI can introspect the registry without poking the runtime
side. Authentication still applies — designers are authenticated users.
"""

from __future__ import annotations

from typing import Any, Sequence

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from flowforge.compiler import build_catalog, validate as validate_def
from flowforge.dsl import WorkflowDef
from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, resolve_principal_extractor
from .registry import WorkflowDefRegistry, get_registry


class ValidateRequest(BaseModel):
	model_config = ConfigDict(extra="forbid")

	definition: dict[str, Any]
	strict: bool = False


class ValidateResponse(BaseModel):
	model_config = ConfigDict(extra="forbid")

	ok: bool
	errors: list[str]
	warnings: list[str]


class DefSummary(BaseModel):
	model_config = ConfigDict(extra="forbid")

	key: str
	version: str
	subject_kind: str
	initial_state: str
	states: list[str]


class ListDefsResponse(BaseModel):
	model_config = ConfigDict(extra="forbid")

	defs: list[DefSummary]


class AiDraftRequest(BaseModel):
	model_config = ConfigDict(extra="forbid")
	description: str
	def_key: str | None = None


def build_designer_router(
	*,
	principal_extractor: PrincipalExtractor | None = None,
	tags: Sequence[str] | None = None,
	allow_test_defaults: bool = False,
	ai_port=None,
	ai_enabled: bool = False,
	rbac=None,
	audit=None,
	settings=None,
) -> APIRouter:
	"""Construct the designer router.

	The returned router carries no prefix; callers compose under
	whatever path they like (e.g. ``/api/v1/workflows``).
	"""

	extractor = resolve_principal_extractor(
		principal_extractor,
		allow_test_defaults=allow_test_defaults,
		surface="build_designer_router",
	)
	router_tags: list[str | Any] = list(tags) if tags else ["flowforge-designer"]
	router = APIRouter(tags=router_tags)

	async def _principal(req_principal: Principal = Depends(extractor)) -> Principal:
		return req_principal

	@router.get("/defs", response_model=ListDefsResponse)
	async def list_defs(
		registry: WorkflowDefRegistry = Depends(get_registry),
		_: Principal = Depends(_principal),
	) -> ListDefsResponse:
		return ListDefsResponse(
			defs=[DefSummary.model_validate(row) for row in registry.list()]
		)

	@router.get("/defs/{key}")
	async def get_def(
		key: str,
		version: str | None = None,
		registry: WorkflowDefRegistry = Depends(get_registry),
		_: Principal = Depends(_principal),
	) -> dict[str, Any]:
		try:
			wd = registry.get(key, version)
		except KeyError as exc:
			raise HTTPException(
				status_code=status.HTTP_404_NOT_FOUND,
				detail=str(exc),
			) from exc
		return wd.model_dump(mode="json")

	@router.post("/defs/validate", response_model=ValidateResponse)
	async def validate_endpoint(
		body: ValidateRequest,
		_: Principal = Depends(_principal),
	) -> ValidateResponse:
		# Run schema + topology checks. Catch the ``strict`` raise so we
		# always return a structured report.
		try:
			report = validate_def(body.definition, strict=body.strict)
		except Exception as exc:
			return ValidateResponse(ok=False, errors=[str(exc)], warnings=[])
		return ValidateResponse(
			ok=report.ok,
			errors=list(report.errors),
			warnings=list(report.warnings),
		)

	@router.get("/catalog")
	async def catalog(
		registry: WorkflowDefRegistry = Depends(get_registry),
		_: Principal = Depends(_principal),
	) -> dict[str, Any]:
		# Pull every (latest-version) def out of the registry and project.
		seen: dict[str, WorkflowDef] = {}
		for row in registry.list():
			key = row["key"]
			if key not in seen:
				seen[key] = registry.get(key)
		return build_catalog(list(seen.values()))

	@router.post("/designer/ai/draft")
	async def ai_draft(body: AiDraftRequest, principal: Principal = Depends(_principal)):
		# Kill switch is read at call time, not cached at startup (U6-9).
		enabled = ai_enabled
		if settings is not None:
			enabled = bool(await settings.get("ai.enabled", tenant_id="default", default=ai_enabled))
		if not enabled or ai_port is None:
			raise HTTPException(status_code=403, detail="AI is not enabled for this tenant")
		if rbac is not None:
			from flowforge.ports.types import Scope
			allowed = await rbac.has_permission(principal, "workflow.ai.use", Scope(tenant_id="default", resource_kind="designer"))
			if not allowed:
				raise HTTPException(status_code=403, detail="AI is not enabled for this tenant")
		if len(body.description) < 10 or len(body.description) > 4000:
			raise HTTPException(status_code=422, detail="description must be 10 to 4000 characters")
		from flowforge_ai.draft import draft_workflow
		outcome = await draft_workflow(body.description, ai=ai_port, model="claude-sonnet-5-5")
		if audit is not None:
			from flowforge.ports.types import AuditEvent
			await audit.record(AuditEvent(
				kind="ai.draft_requested", subject_kind="designer", subject_id=body.def_key or "draft",
				tenant_id="default", actor_user_id=principal.user_id,
				payload={"prompt_sha256": outcome.prompt_sha256, "model": outcome.model, "description_length": len(body.description)},
			))
		return {
			"proposal": outcome.proposal,
			"model": outcome.model,
			"prompt_sha256": outcome.prompt_sha256,
			"validation": {"errors": outcome.errors, "warnings": outcome.warnings},
		}

	return router


__all__ = [
	"DefSummary",
	"ListDefsResponse",
	"ValidateRequest",
	"ValidateResponse",
	"build_designer_router",
]
