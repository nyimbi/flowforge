"""Tasks router (M2)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("")
async def list_tasks():
    return {"items": []}


@router.post("/{task_id}/claim")
async def claim_task(task_id: str):
    return {"id": task_id, "status": "claimed"}


@router.post("/{task_id}/complete")
async def complete_task(task_id: str):
    return {"id": task_id, "status": "completed"}


@router.post("/{task_id}/release")
async def release_task(task_id: str):
    return {"id": task_id, "status": "open"}
