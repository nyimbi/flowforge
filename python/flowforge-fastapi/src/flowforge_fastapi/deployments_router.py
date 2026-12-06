"""Deployment lifecycle router (P1).

Exposes the host-side rollout controller: prepare a deployment, run its
pipeline stages against named evidence, split traffic deterministically,
and pause/resume/rollback without touching already-pinned instances.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from starlette.status import HTTP_201_CREATED

from flowforge.ports.types import Principal
from flowforge_sqlalchemy.deployments import (
    DeploymentRequest,
    PipelineStage,
    RolloutStatus,
    SqlAlchemyDeploymentStore,
    ensure_transition,
    next_percentage,
    run_stage,
)

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class StageEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    evidence: dict[str, Any] = {}


def _view(record: Any) -> dict[str, Any]:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "def_key": record.def_key,
        "blue_version": record.blue_version,
        "green_version": record.green_version,
        "strategy": record.strategy,
        "status": record.status,
        "stage": record.stage,
        "canary_percentage": record.canary_percentage,
        "requested_by": record.requested_by,
        "completed_at": record.completed_at.isoformat() if record.completed_at else None,
        "rolled_back_at": record.rolled_back_at.isoformat() if record.rolled_back_at else None,
    }


def build_deployments_router(
    *,
    store: SqlAlchemyDeploymentStore,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_deployments_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_deployments_router",
    )
    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request,
        principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/deployments", tags=["deployments"])

    async def _load(deployment_id: str, tenant_id: str) -> Any:
        record = await store.get(deployment_id, tenant_id=tenant_id)
        if record is None:
            raise HTTPException(status_code=404, detail="deployment not found")
        return record

    @router.post("", status_code=HTTP_201_CREATED)
    async def create(
        body: DeploymentRequest,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        record = await store.create(body, tenant_id=tenant_id)
        return _view(record)

    @router.get("")
    async def list_deployments(
        def_key: str | None = None,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        records = await store.list(tenant_id=tenant_id, def_key=def_key)
        return {"items": [_view(record) for record in records]}

    @router.get("/resolve")
    async def resolve(
        def_key: str,
        subject: str,
        fallback: str,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, str]:
        version = await store.resolve_version(
            tenant_id=tenant_id, def_key=def_key, subject=subject, fallback=fallback,
        )
        return {"def_key": def_key, "version": version}

    @router.get("/{deployment_id}")
    async def get(
        deployment_id: str,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        return _view(await _load(deployment_id, tenant_id))

    @router.post("/{deployment_id}/start")
    async def start(
        deployment_id: str,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        record = await _load(deployment_id, tenant_id)
        if record.status != RolloutStatus.PREPARED.value:
            raise HTTPException(status_code=409, detail="only a prepared deployment can start")
        record.status = RolloutStatus.RUNNING.value
        await store.save(record)
        return _view(record)

    @router.post("/{deployment_id}/stage")
    async def stage(
        deployment_id: str,
        body: StageEvidence,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        record = await _load(deployment_id, tenant_id)
        if record.status != RolloutStatus.RUNNING.value:
            raise HTTPException(status_code=409, detail="deployment is not running")
        result = run_stage(record.stage, body.evidence)
        if not result.passed:
            raise HTTPException(status_code=422, detail=list(result.failed_gates))
        old_stage = PipelineStage(str(record.stage))
        record.stage = result.next_stage.value
        if old_stage is PipelineStage.CANARY:
            record.canary_percentage = next_percentage(record.canary_percentage)
        if old_stage is PipelineStage.PROMOTE:
            record.canary_percentage = 100
        if result.next_stage is PipelineStage.DONE:
            ensure_transition(record.status, RolloutStatus.COMPLETED)
            record.status = RolloutStatus.COMPLETED.value
            from datetime import datetime, timezone

            record.completed_at = datetime.now(timezone.utc)
        await store.save(record)
        return _view(record)

    @router.post("/{deployment_id}/pause")
    async def pause(
        deployment_id: str,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        record = await _load(deployment_id, tenant_id)
        if record.status != RolloutStatus.RUNNING.value:
            raise HTTPException(status_code=409, detail="only a running deployment can pause")
        record.status = RolloutStatus.PAUSED.value
        await store.save(record)
        return _view(record)

    @router.post("/{deployment_id}/resume")
    async def resume(
        deployment_id: str,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        record = await _load(deployment_id, tenant_id)
        if record.status != RolloutStatus.PAUSED.value:
            raise HTTPException(status_code=409, detail="only a paused deployment can resume")
        record.status = RolloutStatus.RUNNING.value
        await store.save(record)
        return _view(record)

    @router.post("/{deployment_id}/rollback")
    async def rollback(
        deployment_id: str,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        record = await _load(deployment_id, tenant_id)
        try:
            ensure_transition(record.status, RolloutStatus.ROLLED_BACK)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        from datetime import datetime, timezone

        record.status = RolloutStatus.ROLLED_BACK.value
        record.rolled_back_at = datetime.now(timezone.utc)
        record.canary_percentage = 0
        await store.save(record)
        return _view(record)

    return router
