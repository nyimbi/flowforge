"""Connector catalog and per-tenant enablement API (U10)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from starlette.status import HTTP_201_CREATED

from flowforge.ports.types import Principal
from flowforge_connectors.registry import ConnectorManifest, ConnectorRegistry

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class EnableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    credentials_ref: str | None = None


def _view(manifest: ConnectorManifest, record: Any | None) -> dict[str, Any]:
    data = manifest.as_dict()
    data["enabled"] = bool(record is not None and record.enabled)
    data["health"] = record.health if record is not None else "unconfigured"
    return data


def build_connectors_router(
    *,
    registry: ConnectorRegistry,
    store: Any,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
    health_check: Any | None = None,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_connectors_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_connectors_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request, principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/connectors", tags=["connectors"])

    def _manifest(connector_id: str) -> ConnectorManifest:
        manifest = registry.get(connector_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail="connector not found")
        return manifest

    @router.get("")
    async def list_connectors(
        category: str | None = None,
        include_disabled: bool = False,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        records = {r.connector_id: r for r in await store.list_for_tenant(tenant_id=tenant_id)}
        return {
            "items": [
                _view(m, records.get(m.id))
                for m in registry.list(category=category, include_disabled=include_disabled)
            ],
        }

    @router.get("/{connector_id}")
    async def get_connector(
        connector_id: str,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        manifest = _manifest(connector_id)
        record = await store.get(tenant_id=tenant_id, connector_id=connector_id)
        return _view(manifest, record)

    @router.post("/{connector_id}/enable", status_code=HTTP_201_CREATED)
    async def enable(
        connector_id: str,
        body: EnableRequest,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        manifest = _manifest(connector_id)
        if set(manifest.credentials) and not body.credentials_ref:
            raise HTTPException(status_code=422, detail="credentials_ref is required")
        record = await store.enable(
            tenant_id=tenant_id, connector_id=connector_id,
            credentials_ref=body.credentials_ref,
        )
        return _view(manifest, record)

    @router.post("/{connector_id}/disable")
    async def disable(
        connector_id: str,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        manifest = _manifest(connector_id)
        await store.disable(tenant_id=tenant_id, connector_id=connector_id)
        record = await store.get(tenant_id=tenant_id, connector_id=connector_id)
        return _view(manifest, record)

    @router.get("/{connector_id}/health")
    async def health(
        connector_id: str,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, str]:
        _manifest(connector_id)
        if health_check is None:
            return {"status": "unconfigured"}
        status = await health_check(tenant_id=tenant_id, connector_id=connector_id)
        if status not in {"ok", "unconfigured", "failed"}:
            raise HTTPException(status_code=422, detail="invalid health status")
        record = await store.set_health(
            tenant_id=tenant_id, connector_id=connector_id, status=status,
        )
        return {"status": record.health if record is not None else "unconfigured"}

    return router
