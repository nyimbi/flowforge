"""Ops console router (M5)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/ops", tags=["ops"])


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/instances")
async def list_instances():
    return {"items": []}


@router.get("/stuck")
async def list_stuck(limit: int = 100):
    from flowforge.engine.stuck import stuck_threshold_seconds
    return {"items": [], "threshold_seconds": stuck_threshold_seconds(None), "limit": limit}
