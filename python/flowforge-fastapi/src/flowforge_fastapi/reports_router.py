"""Reports, saved views and threshold alerts (U35)."""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver

ALLOWED_KEYS = {"state", "def_key", "since", "until", "metric"}


class SavedView(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    view_id: str
    name: str
    query: dict[str, Any]


class AlertRule(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    metric: str
    operator: str
    threshold: float
    window_minutes: int = 60
    route: str = "default"


def build_reports_router(
    *,
    session_factory: Any,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
    routing_port: Any | None = None,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_reports_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_reports_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request, principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/reports", tags=["reports"])

    @router.get("/summary")
    async def summary(
        days: int = 28,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        if days < 1 or days > 365:
            raise HTTPException(status_code=422, detail="days must be 1..365")
        since = datetime.now(timezone.utc) - timedelta(days=days)
        async with session_factory() as session:
            rows = (await session.execute(text(
                "SELECT bucket_start, state, exited_count, breach_count, "
                "dwell_seconds_sum FROM workflow_metrics_rollup "
                "WHERE tenant_id = :tenant AND bucket_start >= :since "
                "ORDER BY bucket_start"
            ), {"tenant": tenant_id, "since": since})).all()
        values = [float(row[3]) for row in rows]
        return {
            "buckets": len(rows),
            "breaches": sum(values),
            "cycle_time_seconds": round(
                sum(float(row[4]) for row in rows) / max(1, sum(float(row[2]) for row in rows)), 2,
            ),
            "forecast": _forecast(values),
            "anomaly": _anomaly(values),
        }

    @router.post("/views", status_code=201)
    async def save_view(
        body: SavedView,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, str]:
        unknown = set(body.query) - ALLOWED_KEYS
        if unknown:
            raise HTTPException(status_code=422, detail="unknown query key: " + ",".join(sorted(unknown)))
        from flowforge.ids import new_id

        async with session_factory() as session:
            await session.execute(text(
                "INSERT OR REPLACE INTO workflow_saved_views "
                "(tenant_id, view_id, name, query_json, created_by, updated_at) "
                "VALUES (:tenant, :view, :name, :query, :actor, :now)"
            ), {
                "tenant": tenant_id, "view": body.view_id, "name": body.name,
                "query": json.dumps(body.query, sort_keys=True),
                "actor": principal.user_id, "now": datetime.now(timezone.utc),
            })
            await session.commit()
        return {"view_id": body.view_id, "status": "saved"}

    @router.get("/views")
    async def list_views(tenant_id: str = Depends(_tenant_dep)) -> dict[str, Any]:
        async with session_factory() as session:
            rows = (await session.execute(text(
                "SELECT view_id, name, query_json FROM workflow_saved_views "
                "WHERE tenant_id = :tenant ORDER BY view_id"
            ), {"tenant": tenant_id})).all()
        return {"items": [
            {"view_id": row[0], "name": row[1], "query": json.loads(row[2])}
            for row in rows
        ]}

    @router.post("/alerts/check")
    async def check_alert(
        body: AlertRule,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        if body.operator not in {">", "<", ">=", "<="} or body.window_minutes < 1:
            raise HTTPException(status_code=422, detail="invalid alert rule")
        since = datetime.now(timezone.utc) - timedelta(minutes=body.window_minutes)
        async with session_factory() as session:
            rows = (await session.execute(text(
                "SELECT breach_count FROM workflow_metrics_rollup "
                "WHERE tenant_id = :tenant AND bucket_start >= :since"
            ), {"tenant": tenant_id, "since": since})).all()
        observed = sum(float(row[0]) for row in rows)
        fired = {
            ">": observed > body.threshold, "<": observed < body.threshold,
            ">=": observed >= body.threshold, "<=": observed <= body.threshold,
        }[body.operator]
        if fired and routing_port is not None:
            await routing_port.route(body.route, {"metric": body.metric, "observed": observed})
        return {"fired": fired, "observed": observed, "route": body.route}

    return router


def _forecast(values: list[float]) -> float:
    """Ordinary least squares forecast of the next bucket."""
    if len(values) < 2:
        return values[0] if values else 0.0
    mean_x = (len(values) - 1) / 2
    mean_y = statistics.fmean(values)
    denominator = sum((index - mean_x) ** 2 for index in range(len(values)))
    slope = sum(
        (index - mean_x) * (value - mean_y)
        for index, value in enumerate(values)
    ) / denominator
    return round(max(0.0, mean_y + slope), 2)


def _anomaly(values: list[float]) -> bool:
    """Flag a value far above the median; robust for small samples."""
    if len(values) < 3:
        return False
    baseline = statistics.median(values)
    if baseline <= 0:
        return False
    return max(values) > 3 * baseline or min(values) < baseline / 3
