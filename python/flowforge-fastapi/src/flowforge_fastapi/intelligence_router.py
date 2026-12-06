"""Process intelligence API: mining, KPIs and prediction (P2)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from flowforge.ports.types import Principal
from flowforge_sqlalchemy.intelligence import (
    CaseEvent,
    KpiSpec,
    directly_follows,
    discover_variants,
    evaluate_kpi,
    load_case_events,
    predict_remaining_seconds,
    risk_score,
)

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)


class MiningRequest(_Strict):
    def_key: str
    since: datetime | None = None
    until: datetime | None = None


class ConformanceRequest(MiningRequest):
    allowed: list[list[str]]


class PredictRequest(_Strict):
    def_key: str
    current: list[str]
    default_seconds: float = 3600.0
    deviant: list[str] = []
    breaches: int = 0


def build_intelligence_router(
    *,
    session_factory: Any,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_intelligence_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_intelligence_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request,
        principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/intelligence", tags=["intelligence"])

    async def _events(body: MiningRequest, tenant_id: str) -> list[CaseEvent]:
        async with session_factory() as session:
            return await load_case_events(
                session, tenant_id=tenant_id, def_key=body.def_key,
                since=body.since, until=body.until,
            )

    @router.post("/variants")
    async def variants(
        body: MiningRequest,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        events = await _events(body, tenant_id)
        edges = [
            {"from": src, "to": dst, "count": count}
            for (src, dst), count in sorted(directly_follows(events).items())
        ]
        return {
            "variants": [variant.as_dict() for variant in discover_variants(events)],
            "directly_follows": edges,
        }

    @router.post("/conformance")
    async def conformance(
        body: ConformanceRequest,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        from flowforge_sqlalchemy.intelligence import conformance_gaps

        events = await _events(body, tenant_id)
        return {"gaps": [gap.as_dict() for gap in conformance_gaps(events, body.allowed)]}

    @router.post("/kpi")
    async def kpi(
        body: KpiSpec,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        async with session_factory() as session:
            items = await evaluate_kpi(session, body, tenant_id=tenant_id)
        return {"name": body.name, "items": items}

    @router.post("/predict")
    async def predict(
        body: PredictRequest,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        async with session_factory() as session:
            events = await load_case_events(
                session, tenant_id=tenant_id, def_key=body.def_key,
            )
        grouped: dict[str, list[CaseEvent]] = {}
        for event in events:
            grouped.setdefault(event.case_id, []).append(event)
        histories: dict[tuple[str, ...], list[float]] = {}
        for case_events in grouped.values():
            ordered = sorted(case_events, key=lambda e: (e.occurred_at, e.seq))
            trace = tuple(e.activity for e in ordered)
            duration = (ordered[-1].occurred_at - ordered[0].occurred_at).total_seconds()
            histories.setdefault(trace, []).append(duration)
        return {
            "remaining_seconds": predict_remaining_seconds(
                body.current, histories, default_seconds=body.default_seconds,
            ),
            "risk_score": risk_score(
                body.current, deviant=body.deviant, breaches=body.breaches,
            ),
        }

    return router
