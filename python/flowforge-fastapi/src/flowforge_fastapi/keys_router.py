"""Signing key lifecycle and JWKS endpoint (U36)."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class RotateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    confirmation: str


def _jwks(pem: str, key_id: str) -> dict[str, str]:
    from cryptography.hazmat.primitives import serialization

    public: Any = serialization.load_pem_public_key(pem.encode())
    numbers: Any = public.public_numbers()
    encode = lambda value: base64.urlsafe_b64encode(
        value.to_bytes((value.bit_length() + 7) // 8, "big")
    ).decode().rstrip("=")
    return {"kid": key_id, "kty": "RSA", "n": encode(numbers.n), "e": encode(numbers.e)}


def build_keys_router(
    *,
    session_factory: Any,
    key_generator: Any,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_keys_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_keys_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request, principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/keys", tags=["keys"])

    async def _get(key_id: str, tenant_id: str) -> dict[str, Any] | None:
        async with session_factory() as session:
            row = (await session.execute(text(
                "SELECT key_id, public_key_pem, status FROM workflow_signing_keys "
                "WHERE tenant_id = :tenant AND key_id = :key"
            ), {"tenant": tenant_id, "key": key_id})).first()
        if row is None:
            return None
        return {"key_id": row[0], "public_key_pem": row[1], "status": row[2]}

    @router.post("", status_code=201)
    async def generate(tenant_id: str = Depends(_tenant_dep)) -> dict[str, Any]:
        key_id, pem = await key_generator.generate()
        async with session_factory() as session:
            await session.execute(text(
                "INSERT INTO workflow_signing_keys "
                "(tenant_id, key_id, algorithm, public_key_pem, created_at, status) "
                "VALUES (:tenant, :key, 'RS256', :pem, :now, 'active')"
            ), {"tenant": tenant_id, "key": key_id, "pem": pem,
                "now": datetime.now(timezone.utc)})
            await session.commit()
        return {"key_id": key_id, "public_key_pem": pem, "status": "active"}

    @router.post("/{key_id}/rotate")
    async def rotate(
        key_id: str, body: RotateRequest,
        principal: Principal = Depends(_principal_dep),
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        key = await _get(key_id, tenant_id)
        if key is None:
            raise HTTPException(status_code=404, detail="key not found")
        if body.confirmation != key_id:
            raise HTTPException(status_code=422, detail="confirmation must match key_id")
        new_id, pem = await key_generator.generate()
        async with session_factory() as session:
            await session.execute(text(
                "UPDATE workflow_signing_keys SET status='rotated', rotated_at=:now "
                "WHERE tenant_id=:tenant AND key_id=:key"
            ), {"tenant": tenant_id, "key": key_id, "now": datetime.now(timezone.utc)})
            await session.execute(text(
                "INSERT INTO workflow_signing_keys "
                "(tenant_id, key_id, algorithm, public_key_pem, created_at, status) "
                "VALUES (:tenant, :key, 'RS256', :pem, :now, 'active')"
            ), {"tenant": tenant_id, "key": new_id, "pem": pem,
                "now": datetime.now(timezone.utc)})
            await session.commit()
        return {"key_id": new_id, "status": "active", "rotated_from": key_id}

    @router.post("/{key_id}/revoke")
    async def revoke(
        key_id: str, body: RotateRequest,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, str]:
        key = await _get(key_id, tenant_id)
        if key is None:
            raise HTTPException(status_code=404, detail="key not found")
        if body.confirmation != key_id:
            raise HTTPException(status_code=422, detail="confirmation must match key_id")
        async with session_factory() as session:
            await session.execute(text(
                "UPDATE workflow_signing_keys SET status='revoked', revoked_at=:now "
                "WHERE tenant_id=:tenant AND key_id=:key"
            ), {"tenant": tenant_id, "key": key_id, "now": datetime.now(timezone.utc)})
            await session.commit()
        return {"key_id": key_id, "status": "revoked"}

    @router.get("/.well-known/jwks.json")
    async def jwks(tenant_id: str = Depends(_tenant_dep)) -> dict[str, Any]:
        async with session_factory() as session:
            rows = (await session.execute(text(
                "SELECT key_id, public_key_pem FROM workflow_signing_keys "
                "WHERE tenant_id=:tenant AND status='active'"
            ), {"tenant": tenant_id})).all()
        return {"keys": [_jwks(row[1], row[0]) for row in rows]}

    return router
