"""Signed bundle import/export HTTP surface (U40)."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from flowforge.dsl.bundle import BundleInvalid, build_bundle, verify_bundle


class _HmacSigner:
    def __init__(self, secret: bytes) -> None:
        self.secret = secret

    def sign(self, payload: bytes) -> str:
        return hmac.new(self.secret, payload, hashlib.sha256).hexdigest()

    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


class BundleImport(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    document: dict[str, Any]


def build_bundles_router(*, secret: str, registry: dict[str, dict[str, Any]] | None = None) -> APIRouter:
    signer = _HmacSigner(secret.encode())
    definitions = registry if registry is not None else {}
    router = APIRouter(prefix="/bundles", tags=["bundles"])

    @router.post("/import", status_code=201)
    async def import_bundle(body: BundleImport) -> dict[str, Any]:
        try:
            verified = verify_bundle(body.document, verifier=signer)
        except BundleInvalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        for definition in verified:
            definitions[definition.key] = definition.model_dump(mode="json")
        return {"imported": [definition.key for definition in verified], "status": "draft"}

    @router.get("/{key}/export")
    async def export_bundle(key: str) -> dict[str, Any]:
        if key not in definitions:
            raise HTTPException(status_code=404, detail="definition not found")
        return build_bundle([definitions[key]], signer=signer)

    return router
