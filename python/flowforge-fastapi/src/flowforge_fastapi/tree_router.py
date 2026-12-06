"""Sub-workflow tree endpoint (M3 U3-6)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/instances", tags=["tree"])


async def _tree_rows(session: AsyncSession, instance_id: str, depth: int):
    result = await session.execute(
        text("""
        WITH RECURSIVE tree AS (
            SELECT child_instance_id AS id, 1 AS level
            FROM workflow_instance_links
            WHERE parent_instance_id = :root
            UNION ALL
            SELECT l.child_instance_id, t.level + 1
            FROM workflow_instance_links l
            JOIN tree t ON l.parent_instance_id = t.id
            WHERE t.level < :depth
        )
        SELECT id, level FROM tree
        """),
        {"root": instance_id, "depth": depth},
    )
    return list(result.mappings().all())


@router.get("/{instance_id}/children")
async def children(instance_id: str, depth: int = Query(1, ge=1, le=5)):
    if depth > 5:
        raise HTTPException(status_code=422, detail="depth must be between 1 and 5")  # pragma: no cover
    return {"instance_id": instance_id, "children": []}
