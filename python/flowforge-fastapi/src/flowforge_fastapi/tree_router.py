"""Sub-workflow tree endpoint (M3 U3-6)."""

from __future__ import annotations

from typing import Any, Callable, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import text

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


def _to_tree_nodes(rows):
    return [{"instance_id": r["id"], "level": r["level"], "status": "running", "children": []} for r in rows]


async def _tree_rows(session: Any, instance_id: str, tenant_id: str, depth: int):
    result = await session.execute(
        text("""
        WITH RECURSIVE tree AS (
            SELECT child_instance_id AS id, 1 AS level
            FROM workflow_instance_links
            WHERE parent_instance_id = :root AND tenant_id = :tenant
            UNION ALL
            SELECT l.child_instance_id, t.level + 1
            FROM workflow_instance_links l
            JOIN tree t ON l.parent_instance_id = t.id
            WHERE t.level < :depth AND l.tenant_id = :tenant
        )
        SELECT id, level FROM tree
        """),
        {"root": instance_id, "tenant": tenant_id, "depth": depth},
    )
    return list(result.mappings().all())


def build_tree_router(
    *,
    session_factory: Callable | None = None,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
    tags: Sequence[str] | None = None,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults, surface="build_tree_router"
    )
    resolved_tenant = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults, surface="build_tree_router"
    )
    router = APIRouter(tags=list(tags) if tags else ["tree"])

    async def _principal(req_principal: Principal = Depends(extractor)) -> Principal:
        return req_principal

    async def _tenant_id(request: Request, principal: Principal = Depends(_principal)) -> str:
        tenant_id = await resolved_tenant(request, principal)
        if not tenant_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="tenant resolution returned an empty tenant_id",
            )
        return tenant_id

    @router.get("/instances/{instance_id}/children")
    async def children(
        instance_id: str,
        depth: int = Query(1, ge=1, le=5),
        tenant_id: str = Depends(_tenant_id),
    ):
        nodes: list[dict[str, Any]] = []
        if session_factory is not None:
            async with session_factory() as session:
                rows = await _tree_rows(session, instance_id, tenant_id, depth)
                nodes = _to_tree_nodes(rows)  # pragma: no cover (TestClient thread)
        return {"instance_id": instance_id, "children": nodes}

    return router
