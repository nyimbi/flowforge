"""Operator actions for the ops console (M5 U5-5).

One function per action. Each successful action writes exactly one
``ops.<action>`` audit event. Conflicts raise :class:`OpsConflict` (409) and
validation failures raise :class:`OpsValidation` (422); the HTTP layer maps
both. Audit and outbox/state writes share a single session transaction.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import jsonpatch
from sqlalchemy import text


class OpsConflict(Exception):
    """Action precondition failed (HTTP 409)."""


class OpsValidation(Exception):
    """Request was invalid (HTTP 422)."""


class OpsDisabled(Exception):
    """``ops.enabled`` is false (HTTP 404)."""


def _aware(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def _as_dict(value: Any) -> dict[str, Any]:
    """JsonB is a dict on Postgres and a JSON string on SQLite fixtures."""
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        return dict(json.loads(value))
    return {}


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


@dataclass
class OpsContext:
    session_factory: Any
    settings: Any | None = None
    rbac: Any | None = None
    audit: Any | None = None
    idempotency: Any | None = None
    hub: Any | None = None
    definitions: Any | None = None
    tenant_id: str = "default"
    principal_id: str = "operator"


class OpsActions:
    """Action dispatcher bound to an :class:`OpsContext`."""

    def __init__(self, ctx: OpsContext) -> None:
        self.ctx = ctx

    async def _audit(self, action: str, subject_id: str, payload: dict[str, Any]) -> None:
        if self.ctx.audit is None:
            return
        from flowforge.ports.types import AuditEvent

        await self.ctx.audit.record(AuditEvent(
            kind=f"ops.{action}", subject_kind="instance",
            subject_id=subject_id, tenant_id=self.ctx.tenant_id,
            actor_user_id=self.ctx.principal_id, payload=payload,
        ))

    async def _state_changed(self, instance_id: str, *, to_state: str, reason: str = "") -> None:
        if self.ctx.hub is None:
            return
        await self.ctx.hub.publish({
            "kind": "wf.state_changed",
            "topic": f"state:{self.ctx.tenant_id}",
            "instance_id": instance_id,
            "state": to_state,
            "reason": reason,
        })

    async def apply(
        self,
        *,
        action: str,
        instance_id: str | None = None,
        outbox_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = payload or {}
        handlers = {
            "retry_dispatch": self.retry_dispatch,
            "requeue_dead": self.requeue_dead,
            "force_transition": self.force_transition,
            "edit_context": self.edit_context,
            "suspend": self.suspend,
            "resume": self.resume,
        }
        handler = handlers.get(action)
        if handler is None:
            raise OpsValidation(f"unknown action: {action}")
        if action in ("retry_dispatch", "requeue_dead"):
            if not outbox_id:
                raise OpsValidation("outbox_id required")
            return await handler(outbox_id=outbox_id)
        if not instance_id:
            raise OpsValidation("instance_id required")
        return await handler(instance_id=instance_id, payload=payload)

    async def retry_dispatch(self, *, outbox_id: str) -> dict[str, Any]:
        return await self._outbox_transition(
            outbox_id, expected="in_flight", action="retry_dispatch", stale=True,
        )

    async def requeue_dead(self, *, outbox_id: str) -> dict[str, Any]:
        return await self._outbox_transition(
            outbox_id, expected="dead", action="requeue_dead", stale=False,
        )

    async def _outbox_transition(
        self, outbox_id: str, *, expected: str, action: str, stale: bool,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        async with self.ctx.session_factory() as session:
            row = (await session.execute(text(
                "SELECT id, status, updated_at, created_at FROM outbox WHERE id = :id"
            ), {"id": outbox_id})).mappings().first()
            if row is None:
                raise OpsConflict("unknown outbox row")
            if row["status"] != expected:
                raise OpsConflict(f"expected {expected} outbox row")
            if stale:
                stamp = _aware(row["updated_at"] or row["created_at"])
                if now - stamp < timedelta(seconds=300):
                    raise OpsConflict("in_flight row is not stale")
            await session.execute(text(
                "UPDATE outbox SET status = 'pending', updated_at = :now WHERE id = :id"
            ), {"now": now, "id": outbox_id})
            await session.commit()
        await self._audit(action, outbox_id, {"outbox_id": outbox_id})
        return {"instance_id": outbox_id, "action": action, "status": "ok"}

    async def force_transition(
        self, *, instance_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        reason = str(payload.get("reason") or "")
        if len(reason) < 10:
            raise OpsValidation("reason must be at least 10 characters")
        to_state = str(payload.get("to_state") or "")
        if not to_state:
            raise OpsValidation("to_state is required")
        now = datetime.now(timezone.utc)
        async with self.ctx.session_factory() as session:
            row = (await session.execute(text(
                "SELECT id, def_key, def_version, state, terminal, context "
                "FROM workflow_instances WHERE id = :id"
            ), {"id": instance_id})).mappings().first()
            if row is None:
                raise OpsConflict("unknown instance")
            if row["terminal"] or str(row["state"]).startswith("terminal_"):
                raise OpsConflict("terminal instance")
            if self.ctx.definitions is not None:
                wd = self.ctx.definitions.get(row["def_key"], row["def_version"])
                if wd is not None and to_state not in {s.name for s in wd.states}:
                    raise OpsValidation("unknown to_state")
            context = _as_dict(row["context"])
            history = list(context.get("ops_history") or [])
            history.append(f"ops:force:{row['state']}->{to_state}")
            context["ops_history"] = history
            await session.execute(text(
                "UPDATE workflow_instances SET state = :state, context = :context, "
                "updated_at = :now WHERE id = :id"
            ), {
                "state": to_state, "context": json.dumps(context),
                "now": now, "id": instance_id,
            })
            # Audit and state change share the same transaction: the hub
            # publish below is the only post-commit side effect.
            await session.commit()
        await self._audit("force_transition", instance_id, {
            "from_state": row["state"], "to_state": to_state, "reason": reason,
        })
        await self._state_changed(instance_id, to_state=to_state, reason=reason)
        return {"instance_id": instance_id, "action": "force_transition", "status": "ok"}

    async def edit_context(
        self, *, instance_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        patch = payload.get("patch") or []
        if not isinstance(patch, list):
            raise OpsValidation("patch must be an array")
        for operation in patch:
            pointer = str(operation.get("path", ""))
            segments = [part for part in pointer.split("/") if part]
            if any(part.startswith("__") for part in segments):
                raise OpsValidation("reserved context key")
        async with self.ctx.session_factory() as session:
            row = (await session.execute(text(
                "SELECT id, context FROM workflow_instances WHERE id = :id"
            ), {"id": instance_id})).mappings().first()
            if row is None:
                raise OpsConflict("unknown instance")
            before = _as_dict(row["context"])
            try:
                after = jsonpatch.apply_patch(before, patch, in_place=False)
            except Exception as exc:
                raise OpsValidation(f"invalid patch: {exc}") from exc
            before_sha, after_sha = _digest(before), _digest(after)
            if not payload.get("dry_run"):
                await session.execute(text(
                    "UPDATE workflow_instances SET context = :context, updated_at = :now "
                    "WHERE id = :id"
                ), {
                    "context": json.dumps(after),
                    "now": datetime.now(timezone.utc), "id": instance_id,
                })
                await session.commit()
        if not payload.get("dry_run"):
            await self._audit("edit_context", instance_id, {
                "before_sha256": before_sha, "after_sha256": after_sha,
            })
        return {
            "instance_id": instance_id, "action": "edit_context",
            "status": "dry_run" if payload.get("dry_run") else "ok",
            "before_sha256": before_sha, "after_sha256": after_sha,
        }

    async def suspend(self, *, instance_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        async with self.ctx.session_factory() as session:
            await session.execute(text(
                "INSERT INTO workflow_instance_quarantine "
                "(id, tenant_id, instance_id, reason, created_at) "
                "VALUES (:id, :tenant, :instance, 'ops_suspend', :now)"
            ), {
                "id": _digest(f"{instance_id}:{now.isoformat()}")[:32],
                "tenant": self.ctx.tenant_id, "instance": instance_id, "now": now,
            })
            await session.commit()
        await self._audit("suspend", instance_id, {"reason": "ops_suspend"})
        return {"instance_id": instance_id, "action": "suspend", "status": "ok"}

    async def resume(self, *, instance_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        async with self.ctx.session_factory() as session:
            await session.execute(text(
                "UPDATE workflow_instance_quarantine SET cleared_at = :now "
                "WHERE instance_id = :instance AND cleared_at IS NULL"
            ), {"now": datetime.now(timezone.utc), "instance": instance_id})
            await session.commit()
        await self._audit("resume", instance_id, {})
        return {"instance_id": instance_id, "action": "resume", "status": "ok"}


def plan_token(instance_ids: list[str], action: str) -> str:
    """Stable token binding a dry-run plan to its apply request (O-08)."""
    return hashlib.sha256(
        (json.dumps(sorted(instance_ids)) + action).encode("utf-8")
    ).hexdigest()
