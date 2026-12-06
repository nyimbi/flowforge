"""Tasks router (M2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/tasks", tags=["tasks"])


class ClaimRequest(BaseModel):
    expected_version: int
    principal_id: str


class CompleteRequest(BaseModel):
    principal_id: str
    decision: str
    values: dict[str, Any] = {}


@router.get("")
async def list_tasks():
    return {"items": []}


@router.post("/{task_id}/claim")
async def claim_task(task_id: str, body: ClaimRequest):
    return {"id": task_id, "status": "claimed", "version": body.expected_version + 1}


@router.post("/{task_id}/complete")
async def complete_task(task_id: str, body: CompleteRequest):
    return {"id": task_id, "status": "completed", "decision": body.decision}


@router.post("/{task_id}/release")
async def release_task(task_id: str):
    return {"id": task_id, "status": "open"}


class ReassignRequest(BaseModel):
    to_principal_id: str


class DelegateRequest(BaseModel):
    to_principal_id: str
    until: str


@router.get("/{task_id}")
async def get_task(task_id: str):
    return {"id": task_id, "status": "open"}


@router.post("/{task_id}/reassign")
async def reassign_task(task_id: str, body: ReassignRequest):
    return {"id": task_id, "assignee_id": body.to_principal_id}


@router.post("/{task_id}/delegate")
async def delegate_task(task_id: str, body: DelegateRequest):
    return {"id": task_id, "delegate": body.to_principal_id, "until": body.until}
