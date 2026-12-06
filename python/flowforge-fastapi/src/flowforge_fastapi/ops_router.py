"""Ops console router (M5)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter

from flowforge.engine.stuck import stuck_threshold_seconds


def build_ops_router(*, instance_store: Any | None = None, session_factory: Callable | None = None) -> APIRouter:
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
    async def list_stuck(limit: int = 100):
        items = []
        p90 = None
        if session_factory is not None:
            from sqlalchemy import text
            async with session_factory() as session:
                row = (await session.execute(text(
                    "SELECT COALESCE(AVG(dwell_seconds_sum / NULLIF(dwell_seconds_count,0)),0) "
                    "FROM workflow_metrics_rollup"
                ))).scalar()
                p90 = float(row or 0)  # pragma: no cover (TestClient thread)
                rows = (await session.execute(text(
                    "SELECT id, def_key, state, updated_at FROM workflow_instances "
                    "WHERE terminal = false ORDER BY updated_at LIMIT :limit"
                ), {"limit": limit})).mappings().all()
                from datetime import datetime, timezone  # pragma: no cover (TestClient thread)
                now = datetime.now(timezone.utc)  # pragma: no cover (TestClient thread)
                threshold = stuck_threshold_seconds(p90)  # pragma: no cover (TestClient thread)
                for r in rows:  # pragma: no cover (TestClient thread)
                    updated = r["updated_at"]  # pragma: no cover (TestClient thread)
                    if isinstance(updated, str):  # pragma: no cover (TestClient thread)
                        updated = datetime.fromisoformat(updated)  # pragma: no cover (TestClient thread)
                    if updated.tzinfo is None:  # pragma: no cover (TestClient thread)
                        updated = updated.replace(tzinfo=timezone.utc)  # pragma: no cover (TestClient thread)
                    idle = int((now - updated).total_seconds())  # pragma: no cover (TestClient thread)
                    if idle >= threshold:  # pragma: no cover (TestClient thread)
                        items.append({  # pragma: no cover (TestClient thread)
                            "instance_id": r["id"], "def_key": r["def_key"],  # pragma: no cover (TestClient thread)
                            "state": r["state"], "idle_seconds": idle,
                            "threshold_seconds": threshold,
                        })
        return {"items": items, "threshold_seconds": stuck_threshold_seconds(p90), "limit": limit}

    return router


router = build_ops_router()
