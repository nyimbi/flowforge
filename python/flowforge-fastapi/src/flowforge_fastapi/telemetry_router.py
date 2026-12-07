"""Product telemetry ingestion endpoint (U11)."""

from __future__ import annotations

from hashlib import sha256
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class TelemetryBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    events: list[dict[str, Any]] = Field(min_length=1, max_length=100)


def build_telemetry_router(
    *,
    collector: Any,
    salt: str = "flowforge",
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_telemetry_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_telemetry_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request, principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/telemetry", tags=["telemetry"])

    @router.post("/events")
    async def record_events(
        body: TelemetryBatch,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, int]:
        from flowforge_otel.telemetry import TelemetryEvent

        session_hash = sha256(
            f"{salt}:{tenant_id}:{principal.user_id}".encode("utf-8")
        ).hexdigest()[:16]
        accepted = 0
        for item in body.events:
            if not item.get("consent"):
                continue
            accepted += int(await collector.record(TelemetryEvent(
                name=str(item.get("name", "")),
                properties=dict(item.get("properties") or {}),
                consent=True,
                session_id=session_hash,
            )))
        return {"accepted": accepted, "pending": collector.pending}

    @router.get("/health")
    async def health() -> dict[str, int]:
        return {"pending": collector.pending}

    return router
