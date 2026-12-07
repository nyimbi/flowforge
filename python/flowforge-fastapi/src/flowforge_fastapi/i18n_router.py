"""i18n catalog HTTP surface with generated-catalog fallback (U39)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class Translation(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    lang: str
    key: str
    value: str


def build_i18n_router(
    *,
    session_factory: Any,
    local_catalog: dict[str, str] | None = None,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_i18n_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_i18n_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(request: Request, principal: Principal = Depends(_principal_dep)) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/i18n", tags=["i18n"])

    @router.get("/{lang}/{key}")
    async def get(lang: str, key: str, tenant_id: str = Depends(_tenant_dep)) -> dict[str, str]:
        async with session_factory() as session:
            row = (await session.execute(text(
                "SELECT value FROM i18n_catalog "
                "WHERE tenant_id=:tenant AND lang=:lang AND key=:key"
            ), {"tenant": tenant_id, "lang": lang, "key": key})).first()
        if row is not None:
            return {"key": key, "value": str(row[0])}
        fallback = (local_catalog or {}).get(key)
        if fallback is None:
            raise HTTPException(status_code=404, detail="translation missing")
        return {"key": key, "value": fallback}

    @router.put("/{lang}/{key}", status_code=201)
    async def upsert(
        lang: str, key: str, body: Translation,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, str]:
        if lang != body.lang or key != body.key:
            raise HTTPException(status_code=422, detail="path and body must match")
        from datetime import datetime, timezone

        async with session_factory() as session:
            await session.execute(text(
                "INSERT OR REPLACE INTO i18n_catalog "
                "(tenant_id, lang, key, value, updated_at) VALUES "
                "(:tenant, :lang, :key, :value, :now)"
            ), {"tenant": tenant_id, "lang": lang, "key": key,
                "value": body.value, "now": datetime.now(timezone.utc)})
            await session.commit()
        return {"key": key, "status": "saved"}

    return router
