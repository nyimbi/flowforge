"""Ops console router (M5, stub)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/ops", tags=["ops"])


@router.get("/health")
async def health():
    return {"status": "ok"}
