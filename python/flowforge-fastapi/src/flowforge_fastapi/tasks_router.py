"""Tasks router (M2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, HTTPException, status
from pydantic import BaseModel

from flowforge.ports.task_inbox import (
    TaskConflict,
    TaskInvalid,
    TaskNotFound,
    TaskNotAllowed,
)
from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, resolve_principal_extractor


class ClaimRequest(BaseModel):
    expected_version: int
    principal_id: str | None = None


class CompleteRequest(BaseModel):
    principal_id: str | None = None
    decision: str
    values: dict[str, Any] = {}


class ReassignRequest(BaseModel):
    to_principal_id: str


class DelegateRequest(BaseModel):
    to_principal_id: str
    until: str


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, TaskInvalid):
        return HTTPException(status_code=422, detail=[{"field": e.field, "code": e.code, "message": e.message} for e in exc.errors])
    if isinstance(exc, TaskNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, TaskNotAllowed):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, TaskConflict):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


def build_tasks_router(
    *,
    inbox: Any | None = None,
    principal_extractor: PrincipalExtractor | None = None,
    allow_test_defaults: bool = False,
    settings: Any | None = None,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults, surface="build_tasks_router"
    )
    async def _tasks_enabled() -> None:
        if settings is not None:
            value = await settings.get("tasks.enabled")
            if not value:
                from fastapi import HTTPException
                raise HTTPException(status_code=404, detail="tasks disabled")

    router = APIRouter(prefix="/tasks", tags=["tasks"], dependencies=[Depends(_tasks_enabled)])

    @router.get("")
    async def list_tasks(principal: Principal = Depends(extractor)):
        if inbox is None:
            return {"items": []}
        try:
            views, cursor = await inbox.list(
                tenant_id="default", principal_id=principal.user_id, scope="group",
                status="open", limit=50, cursor=None,
            )
        except Exception as exc:
            raise _error(exc)
        return {"items": [v.__dict__ for v in views], "next_cursor": cursor}

    @router.post("/{task_id}/claim")
    async def claim_task(
        task_id: str, body: ClaimRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Principal = Depends(extractor),
    ):
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(status_code=400, detail="Idempotency-Key header is required")
        if inbox is None:
            return {"id": task_id, "status": "claimed", "version": body.expected_version + 1}
        from datetime import datetime, timezone
        try:
            v = await inbox.claim(
                task_id=task_id, tenant_id="default",
                principal_id=body.principal_id or principal.user_id,
                expected_version=body.expected_version, now=datetime.now(timezone.utc),
            )
        except Exception as exc:
            raise _error(exc)
        return v.__dict__

    @router.post("/{task_id}/complete")
    async def complete_task(task_id: str, body: CompleteRequest, principal: Principal = Depends(extractor)):
        if inbox is None:
            return {"id": task_id, "status": "completed", "decision": body.decision}
        from datetime import datetime, timezone
        try:
            v = await inbox.complete(
                task_id=task_id, tenant_id="default",
                principal_id=body.principal_id or principal.user_id,
                decision=body.decision, values=body.values, now=datetime.now(timezone.utc),
            )
        except Exception as exc:
            raise _error(exc)
        return v.__dict__

    @router.post("/{task_id}/release")
    async def release_task(task_id: str, principal: Principal = Depends(extractor)):
        if inbox is None:
            return {"id": task_id, "status": "open"}
        from datetime import datetime, timezone
        try:
            v = await inbox.release(task_id=task_id, tenant_id="default", principal_id=principal.user_id, now=datetime.now(timezone.utc))
        except Exception as exc:
            raise _error(exc)
        return v.__dict__

    @router.get("/{task_id}")
    async def get_task(task_id: str, principal: Principal = Depends(extractor)):
        return {"id": task_id, "status": "open"}

    @router.post("/{task_id}/reassign")
    async def reassign_task(task_id: str, body: ReassignRequest, principal: Principal = Depends(extractor)):
        if inbox is None:
            return {"id": task_id, "assignee_id": body.to_principal_id}
        from datetime import datetime, timezone
        try:
            v = await inbox.reassign(task_id=task_id, tenant_id="default", to_principal_id=body.to_principal_id, now=datetime.now(timezone.utc))
        except Exception as exc:
            raise _error(exc)
        return v.__dict__

    @router.post("/{task_id}/delegate")
    async def delegate_task(task_id: str, body: DelegateRequest, principal: Principal = Depends(extractor)):
        if inbox is None:
            return {"id": task_id, "delegate": body.to_principal_id, "until": body.until}
        from datetime import datetime, timezone
        try:
            await inbox.delegate(task_id=task_id, tenant_id="default", from_principal_id=principal.user_id, to_principal_id=body.to_principal_id, until=datetime.fromisoformat(body.until), now=datetime.now(timezone.utc))
        except Exception as exc:
            raise _error(exc)
        return {"id": task_id, "delegate": body.to_principal_id, "until": body.until}

    return router


router = build_tasks_router(allow_test_defaults=True)
