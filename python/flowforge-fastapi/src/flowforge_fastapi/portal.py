"""Short-lived signed form portal links (U38)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Request


class PortalError(ValueError):
    """Raised when a portal token is invalid, expired or replayed."""


@dataclass(frozen=True)
class PortalToken:
    instance_id: str
    task_id: str
    tenant_id: str
    exp: float
    scope: str = "form"
    nonce: str = ""


_NONCES: dict[str, float] = {}


def encode(token: PortalToken, *, secret: str) -> str:
    if token.scope != "form":
        raise PortalError("invalid portal scope")
    payload = base64.urlsafe_b64encode(json.dumps({
        "instance_id": token.instance_id, "task_id": token.task_id,
        "tenant_id": token.tenant_id, "exp": token.exp,
        "scope": token.scope, "nonce": token.nonce,
    }, sort_keys=True, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    return f"{payload}.{signature}"


def decode(value: str, *, secret: str, tenant_id: str, now: float | None = None) -> PortalToken:
    parts = value.split(".")
    if len(parts) != 2:
        raise PortalError("portal link invalid")
    expected = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), parts[0].encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    if not hmac.compare_digest(expected, parts[1]):
        raise PortalError("portal link invalid")
    try:
        raw = json.loads(base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4)))
    except Exception as exc:  # noqa: BLE001 - untrusted payload
        raise PortalError("portal link invalid") from exc
    if raw.get("scope") != "form" or raw.get("tenant_id") != tenant_id:
        raise PortalError("portal link invalid")
    current = time.time() if now is None else now
    if float(raw.get("exp", 0)) < current:
        raise PortalError("portal link expired")
    nonce = str(raw.get("nonce", ""))
    if nonce and nonce in _NONCES:
        raise PortalError("portal link replayed")
    if nonce:
        _NONCES[nonce] = current + 86400
    return PortalToken(
        instance_id=str(raw["instance_id"]), task_id=str(raw["task_id"]),
        tenant_id=tenant_id, exp=float(raw["exp"]), nonce=nonce,
    )


def clear_nonces() -> None:
    _NONCES.clear()


def build_portal_router(*, secret: str, tenant_resolver: Any, allow_test_defaults: bool = False) -> Any:
    """HTTP surface for one-time form links."""
    from fastapi import APIRouter, Depends, HTTPException

    from .auth import resolve_tenant_resolver

    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_portal_router",
    )

    async def _tenant(request: Request) -> str:
        return await tenants(request, None)  # type: ignore[arg-type]

    router = APIRouter(prefix="/portal", tags=["portal"])

    @router.get("/tasks/{token}")
    async def portal_task(token: str, tenant_id: str = Depends(_tenant)) -> dict[str, str]:
        try:
            claims = decode(token, secret=secret, tenant_id=tenant_id)
        except PortalError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "instance_id": claims.instance_id,
            "task_id": claims.task_id,
            "scope": claims.scope,
        }

    return router
