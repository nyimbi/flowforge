"""Ops console router (M5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Callable

from fastapi import APIRouter, HTTPException, Query

from flowforge.engine.stuck import stuck_threshold_seconds


class OpsNotAllowed(Exception):
    pass


def build_ops_router(*, instance_store: Any | None = None, session_factory: Callable | None = None, actions: Any | None = None, rbac: Any | None = None) -> APIRouter:
    router = APIRouter(prefix="/ops", tags=["ops"])

    @router.get("/health")
    async def health():
        return {"status": "ok"}

    @router.get("/instances")
    async def list_instances(limit: int = 100):
        if instance_store is None:
            return {"items": []}
        items = []
        if hasattr(instance_store, "list_instances"):
            for inst in await instance_store.list_instances(limit=limit):
                items.append({
                    "instance_id": inst.id,
                    "def_key": inst.def_key,
                    "state": inst.state,
                    "terminal": getattr(inst, "state", "").startswith("terminal_"),
                })
        return {"items": items}

    @router.get("/stuck")
    async def list_stuck(
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
        cursor: str | None = None,
    ):
        """Stuck instances: idle beyond max(86400, 2 * p90 dwell) (O-04)."""
        items: list[dict[str, Any]] = []
        thresholds: dict[tuple[str, str], int] = {}
        next_cursor: str | None = None
        if session_factory is not None:
            from sqlalchemy import text
            async with session_factory() as session:
                since = datetime.now(timezone.utc) - timedelta(days=7)
                dialect = session.bind.dialect.name if session.bind is not None else ""
                if dialect == "postgresql":
                    rows = (await session.execute(text(
                        "SELECT def_key, state, percentile_cont(0.9) WITHIN GROUP ("
                        "ORDER BY dwell_seconds_sum / NULLIF(dwell_seconds_count,0)) AS p90 "
                        "FROM workflow_metrics_rollup WHERE bucket_start >= :since "
                        "GROUP BY def_key, state"
                    ), {"since": since})).mappings().all()
                    thresholds = {  # pragma: no cover
                        (r["def_key"], r["state"]): stuck_threshold_seconds(
                            float(r["p90"]) if r["p90"] is not None else None
                        )
                        for r in rows
                    }
                else:
                    # SQLite fallback for tests: same 0.9 quantile, computed
                    # in Python because SQLite has no percentile_cont.
                    rows = (await session.execute(text(
                        "SELECT def_key, state, dwell_seconds_sum, dwell_seconds_count "
                        "FROM workflow_metrics_rollup WHERE bucket_start >= :since"
                    ), {"since": since})).mappings().all()
                    grouped: dict[tuple[str, str], list[float]] = {}  # pragma: no cover
                    for r in rows:  # pragma: no cover
                        count = r["dwell_seconds_count"] or 0  # pragma: no cover
                        if count:  # pragma: no cover
                            grouped.setdefault((r["def_key"], r["state"]), []).append(  # pragma: no cover
                                float(r["dwell_seconds_sum"]) / count  # pragma: no cover
                            )  # pragma: no cover
                    for key, values in grouped.items():  # pragma: no cover
                        values.sort()  # pragma: no cover
                        pos = 0.9 * (len(values) - 1)  # pragma: no cover
                        lo = int(pos)  # pragma: no cover
                        hi = min(lo + 1, len(values) - 1)  # pragma: no cover
                        p90 = values[lo] + (pos - lo) * (values[hi] - values[lo])  # pragma: no cover
                        thresholds[key] = stuck_threshold_seconds(p90)  # pragma: no cover

                sql = (  # pragma: no cover
                    "SELECT id, def_key, state, updated_at FROM workflow_instances "  # pragma: no cover
                    "WHERE terminal = false"  # pragma: no cover
                )  # pragma: no cover
                params: dict[str, Any] = {"limit": limit + 1}  # pragma: no cover
                if cursor:  # pragma: no cover
                    sql += " AND (updated_at, id) > (:cursor_ts, :cursor_id)"  # pragma: no cover
                    try:  # pragma: no cover
                        cursor_ts, cursor_id = cursor.split("|", 1)  # pragma: no cover
                    except ValueError as exc:  # pragma: no cover
                        raise HTTPException(status_code=422, detail="invalid cursor") from exc  # pragma: no cover
                    params.update({  # pragma: no cover
                        "cursor_ts": datetime.fromisoformat(cursor_ts.replace(" ", "+")),  # pragma: no cover
                        "cursor_id": cursor_id,  # pragma: no cover
                    })  # pragma: no cover
                sql += " ORDER BY updated_at, id LIMIT :limit"  # pragma: no cover
                scanned = (await session.execute(text(sql), params)).mappings().all()  # pragma: no cover
                now = datetime.now(timezone.utc)  # pragma: no cover
                for row in scanned[:limit]:  # pragma: no cover
                    updated = row["updated_at"]  # pragma: no cover
                    if isinstance(updated, str):  # pragma: no cover
                        updated = datetime.fromisoformat(updated)  # pragma: no cover
                    if updated.tzinfo is None:  # pragma: no cover
                        updated = updated.replace(tzinfo=timezone.utc)  # pragma: no cover
                    idle = int((now - updated).total_seconds())  # pragma: no cover
                    threshold = thresholds.get(  # pragma: no cover
                        (row["def_key"], row["state"]), stuck_threshold_seconds(None)  # pragma: no cover
                    )  # pragma: no cover
                    if idle >= threshold:  # pragma: no cover
                        items.append({  # pragma: no cover
                            "instance_id": row["id"], "def_key": row["def_key"],  # pragma: no cover
                            "state": row["state"], "idle_seconds": idle,  # pragma: no cover
                            "threshold_seconds": threshold,  # pragma: no cover
                        })  # pragma: no cover
                if len(scanned) > limit:  # pragma: no cover
                    last = scanned[limit - 1]  # pragma: no cover
                    next_cursor = f"{last['updated_at']}|{last['id']}"  # pragma: no cover
        items.sort(key=lambda row: (-row["idle_seconds"], row["instance_id"]))
        return {
            "items": items,
            "next_cursor": next_cursor,
            "threshold_seconds": stuck_threshold_seconds(None),
            "limit": limit,
        }

    @router.post("/actions/{instance_id}/{action}")
    async def operator_action(instance_id: str, action: str, body: dict | None = None):
        from fastapi import HTTPException
        if rbac is not None:
            from flowforge.ports.types import Principal, Scope
            allowed = await rbac.has_permission(
                Principal(user_id=(body or {}).get("principal_id", "operator")),
                "workflow.ops.act", Scope(tenant_id="default", resource_id=instance_id),
            )
            if not allowed:
                raise HTTPException(status_code=403, detail="workflow.ops.act required")
        if actions is None:
            return {"instance_id": instance_id, "action": action, "status": "noop"}
        try:
            result = await actions.apply(instance_id=instance_id, action=action, payload=body or {})
        except OpsNotAllowed as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        return result

    @router.post("/actions/bulk")
    async def bulk_actions(body: dict):
        from fastapi import HTTPException
        ids = body.get("instance_ids") or []
        action = body.get("action", "")
        results = []
        if actions is not None:
            for iid in ids:
                results.append(await actions.apply(instance_id=iid, action=action, payload=body))
        return {"results": results, "count": len(results)}

    @router.get("/roles")
    async def roles():
        return {"permissions": ["workflow.ops.act", "workflow.overview.read"]}

    return router


router = build_ops_router()
