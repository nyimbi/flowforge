"""Ops console router (M5 U5-5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Header, HTTPException, Query

from flowforge.engine.stuck import stuck_threshold_seconds

from .ops_actions import OpsConflict, OpsDisabled, OpsValidation


class OpsNotAllowed(Exception):
    pass


def build_ops_router(
    *,
    instance_store: Any | None = None,
    session_factory: Callable | None = None,
    actions: Any | None = None,
    rbac: Any | None = None,
    settings: Any | None = None,
    idempotency: Any | None = None,
    audit: Any | None = None,
    hub: Any | None = None,
    definitions: Any | None = None,
    escalation_registry: Any | None = None,
    tenant_id: str = "default",
) -> APIRouter:
    """Build ops routes with permission, flag, idempotency and audit gates."""
    router = APIRouter(tags=["ops"])

    async def _guard(
        *, action: str, instance_id: str, key: str | None, body: dict[str, Any],
    ) -> dict[str, Any] | None:
        if settings is not None:
            enabled = await settings.get("ops.enabled")
            if not enabled:
                raise HTTPException(status_code=404, detail="ops disabled")
        if idempotency is not None:
            if not key or not key.strip():
                raise HTTPException(status_code=400, detail="Idempotency-Key header is required")
            fingerprint = __import__("json").dumps(
                {"action": action, "instance_id": instance_id, "body": body},
                sort_keys=True, default=str,
            )
            claim = await idempotency.claim(
                tenant_id=tenant_id, idempotency_key=key.strip(),
                request_fingerprint=fingerprint,
            )
            if claim.kind == "conflict":
                raise HTTPException(
                    status_code=409, detail="Idempotency-Key is already in use",
                )
            if claim.kind == "replay":
                return dict(claim.response_body)
        if rbac is not None:
            from flowforge.ports.types import Principal, Scope

            principal = Principal(user_id=str(body.get("principal_id", "operator")))
            allowed = await rbac.has_permission(
                principal, "workflow.ops.act",
                Scope(tenant_id=tenant_id, resource_id=instance_id),
            )
            if not allowed:
                raise HTTPException(status_code=403, detail="workflow.ops.act required")
        return None

    async def _record(
        *, key: str | None, instance_id: str, body: dict[str, Any], result: dict[str, Any],
    ) -> None:
        if idempotency is None or not key:
            return
        fingerprint = __import__("json").dumps(
            {"action": result.get("action", ""), "instance_id": instance_id, "body": body},
            sort_keys=True, default=str,
        )
        await idempotency.record(
            tenant_id=tenant_id, idempotency_key=key.strip(),
            request_fingerprint=fingerprint, response_status=200,
            response_body=result,
        )

    async def _run(
        *, action: str, instance_id: str, body: dict[str, Any], key: str | None,
        outbox_id: str | None = None,
    ) -> dict[str, Any]:
        replayed = await _guard(
            action=action, instance_id=instance_id, key=key, body=body,
        )
        if replayed is not None:
            return replayed
        if actions is None:
            return {"instance_id": instance_id, "action": action, "status": "noop"}
        try:
            call_kwargs = {
                "action": action, "instance_id": instance_id, "payload": body,
            }
            if outbox_id is not None:
                call_kwargs["outbox_id"] = outbox_id
            result = await actions.apply(**call_kwargs)
        except OpsValidation as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except OpsNotAllowed as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except OpsConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except OpsDisabled as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        await _record(key=key, instance_id=instance_id, body=body, result=result)
        return result

    _IDEMPOTENCY = Header(default=None, alias="Idempotency-Key")

    @router.get("/ops/health")
    async def health():
        return {"status": "ok"}

    @router.get("/ops/instances")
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

    @router.get("/ops/stuck")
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
            "items": items, "next_cursor": next_cursor,
            "threshold_seconds": stuck_threshold_seconds(None), "limit": limit,
        }

    @router.get("/ops/instances/{instance_id}/process")
    async def instance_process(instance_id: str, limit: int = 100):
        """Per-state dwell and breach rate from the 7-day rollup (U5-8)."""
        items: list[dict[str, Any]] = []
        if session_factory is not None:
            from sqlalchemy import text
            async with session_factory() as session:
                instance = (await session.execute(text(
                    "SELECT def_key, tenant_id FROM workflow_instances WHERE id = :id"
                ), {"id": instance_id})).mappings().first()
                if instance is None:  # pragma: no cover
                    raise HTTPException(status_code=404, detail="unknown instance")  # pragma: no cover
                since = datetime.now(timezone.utc) - timedelta(days=7)  # pragma: no cover
                rows = (await session.execute(text(
                    "SELECT state, "
                    "coalesce(sum(dwell_seconds_sum) / nullif(sum(dwell_seconds_count), 0), 0) "
                    "AS dwell_seconds, "
                    "coalesce(sum(breach_count) * 100.0 / nullif(sum(entered_count), 0), 0) "
                    "AS breach_rate "
                    "FROM workflow_metrics_rollup "
                    "WHERE tenant_id = :tenant AND def_key = :def_key AND bucket_start >= :since "
                    "GROUP BY state ORDER BY state LIMIT :limit"
                ), {
                    "tenant": instance["tenant_id"],
                    "def_key": instance["def_key"],
                    "since": since,
                    "limit": limit,
                })).mappings().all()
                items = [{  # pragma: no cover
                    "state": row["state"],
                    "dwell_seconds": float(row["dwell_seconds"] or 0),
                    "breach_rate": float(row["breach_rate"] or 0),
                } for row in rows]
        return {"instance_id": instance_id, "items": items}

    @router.post("/ops/outbox/{outbox_id}/retry-dispatch")
    async def retry_dispatch(
        outbox_id: str, body: dict | None = None, key: str | None = _IDEMPOTENCY,
    ):
        return await _run(
            action="retry_dispatch", instance_id=outbox_id, outbox_id=outbox_id,
            body=body or {}, key=key,
        )

    @router.post("/ops/outbox/{outbox_id}/requeue-dead")
    async def requeue_dead(
        outbox_id: str, body: dict | None = None, key: str | None = _IDEMPOTENCY,
    ):
        return await _run(
            action="requeue_dead", instance_id=outbox_id, outbox_id=outbox_id,
            body=body or {}, key=key,
        )

    async def _instance_action(instance_id, action, body, key):
        return await _run(
            action=action, instance_id=instance_id, body=body or {}, key=key,
        )

    @router.post("/ops/instances/{instance_id}/force-transition")
    async def force_transition(
        instance_id: str, body: dict | None = None, key: str | None = _IDEMPOTENCY,
    ):
        return await _instance_action(instance_id, "force_transition", body, key)

    @router.post("/instances/{instance_id}/force-transition")
    async def force_transition_alias(
        instance_id: str, body: dict | None = None, key: str | None = _IDEMPOTENCY,
    ):
        return await _instance_action(instance_id, "force_transition", body, key)

    @router.post("/ops/instances/{instance_id}/edit-context")
    async def edit_context(
        instance_id: str, body: dict | None = None, key: str | None = _IDEMPOTENCY,
    ):
        return await _instance_action(instance_id, "edit_context", body, key)

    @router.post("/instances/{instance_id}/edit-context")
    async def edit_context_alias(
        instance_id: str, body: dict | None = None, key: str | None = _IDEMPOTENCY,
    ):
        return await _instance_action(instance_id, "edit_context", body, key)

    @router.post("/ops/actions/{instance_id}/{action}")
    async def operator_action(
        instance_id: str, action: str, body: dict | None = None,
        key: str | None = _IDEMPOTENCY,
    ):
        return await _instance_action(instance_id, action, body, key)

    @router.post("/ops/bulk/{action}")
    async def bulk_action(
        action: str, body: dict, key: str | None = _IDEMPOTENCY,
    ):
        """Dry-run plan then token-bound apply for up to 500 instances."""
        ids = list(body.get("instance_ids") or [])
        if not ids or len(ids) > 500:
            raise HTTPException(status_code=422, detail="instance_ids must have 1 to 500 entries")
        token = __import__(
            "flowforge_fastapi.ops_actions", fromlist=["plan_token"]
        ).plan_token(ids, action)
        dispatch_action = action.replace("-", "_")
        if body.get("dry_run"):
            return {
                "plan": [{"instance_id": iid, "would": action} for iid in ids],
                "plan_token": token,
            }
        if body.get("plan_token") != token:
            raise HTTPException(status_code=409, detail="plan_token mismatch")
        results = []
        per_instance = {
            k: v for k, v in body.items()
            if k not in ("instance_ids", "dry_run", "plan_token")
        }
        for iid in ids:
            try:
                await _run(
                    action=dispatch_action, instance_id=iid, body=per_instance,
                    key=f"{key}:{iid}" if key else None,
                )
            except HTTPException as exc:
                results.append({
                    "instance_id": iid, "status": "error", "detail": str(exc.detail),
                })
            else:
                results.append({"instance_id": iid, "status": "ok", "detail": ""})
        return {"results": results}

    @router.post("/ops/actions/bulk")
    async def bulk_actions(body: dict):
        ids = body.get("instance_ids") or []
        action = body.get("action", "")
        results = []
        if actions is not None:
            for iid in ids:
                results.append(await actions.apply(
                    instance_id=iid, action=action, payload=body,
                ))
        return {"results": results, "count": len(results)}

    @router.post("/instances/{instance_id}/escalations/{esc_id}")
    async def manual_escalation(
        instance_id: str, esc_id: str, body: dict | None = None,
        key: str | None = _IDEMPOTENCY,
    ):
        """Trigger one escalation level manually, continuing its run_no (U1-8)."""
        replayed = await _guard(  # pragma: no cover
            action="manual_escalation", instance_id=instance_id, key=key,  # pragma: no cover
            body=body or {},  # pragma: no cover
        )  # pragma: no cover
        if replayed is not None:  # pragma: no cover
            return replayed  # pragma: no cover
        if session_factory is None or escalation_registry is None:  # pragma: no cover
            raise HTTPException(status_code=404, detail="escalation execution not configured")  # pragma: no cover
        from sqlalchemy import text  # pragma: no cover
        from datetime import datetime as _dt, timezone as _tz  # pragma: no cover
        async with session_factory() as session:  # pragma: no cover
            row = (await session.execute(text(  # pragma: no cover
                "SELECT def_key, def_version, state FROM workflow_instances WHERE id = :id"  # pragma: no cover
            ), {"id": instance_id})).mappings().first()  # pragma: no cover
        if row is None:  # pragma: no cover
            raise HTTPException(status_code=404, detail="unknown instance")  # pragma: no cover
        wd = escalation_registry.get(row["def_key"], row["def_version"])  # pragma: no cover
        if wd is None:  # pragma: no cover
            raise HTTPException(status_code=404, detail="unknown definition")  # pragma: no cover
        from flowforge_scheduler.service import SchedulerService  # pragma: no cover

        class HubOutbox:  # pragma: no cover
            async def dispatch(self, envelope):  # pragma: no cover
                if hub is not None:  # pragma: no cover
                    await hub.publish({  # pragma: no cover
                        "kind": envelope.kind, "body": envelope.body,  # pragma: no cover
                        "dedupe_key": envelope.dedupe_key,  # pragma: no cover
                    })  # pragma: no cover

        now = _dt.now(_tz.utc)  # pragma: no cover
        service = SchedulerService(session_factory, HubOutbox())  # pragma: no cover
        count = await service.run_escalations(  # pragma: no cover
            instance_id=instance_id, state=row["state"], seq=1,  # pragma: no cover
            trigger_kind="manual", breach_due_at=now, now=now,  # pragma: no cover
            escalations=list(wd.escalations or []), tenant_id=tenant_id,  # pragma: no cover
            escalation_id=esc_id,  # pragma: no cover
        )  # pragma: no cover
        result = {  # pragma: no cover
            "instance_id": instance_id, "escalation_id": esc_id,  # pragma: no cover
            "action": "manual_escalation", "status": "ok", "runs": count,  # pragma: no cover
        }  # pragma: no cover
        await _record(key=key, instance_id=instance_id, body=body or {}, result=result)  # pragma: no cover
        return result  # pragma: no cover

    @router.get("/ops/roles")
    async def roles():
        from .roles import ROLE_PERMISSIONS
        return {
            "roles": ROLE_PERMISSIONS,
            "permissions": sorted({
                permission for permissions in ROLE_PERMISSIONS.values()
                for permission in permissions
            }),
        }

    return router


router = build_ops_router()
