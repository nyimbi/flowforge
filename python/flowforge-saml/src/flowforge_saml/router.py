"""SAML ACS and metadata HTTP surface (U13 completion)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from .assertion import FederationError, decode_post_binding, metadata_document, verify_assertion
from .config import SamlConfig


def config_from_env(environ: Any | None = None) -> SamlConfig:
    """Build config from host environment; certificates may be PEM or a path."""
    env = environ if environ is not None else os.environ
    required = ("FF_SAML_ISSUER", "FF_SAML_IDP_ENTITY_ID",
                "FF_SAML_IDP_SSO_URL", "FF_SAML_AUDIENCE")
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise ValueError("missing SAML settings: " + ", ".join(missing))
    certificate = env.get("FF_SAML_CERTIFICATE_PEM", "")
    if not certificate and env.get("FF_SAML_CERTIFICATE_PATH"):
        certificate = Path(env["FF_SAML_CERTIFICATE_PATH"]).read_text(encoding="utf-8")
    if not certificate:
        raise ValueError("missing SAML signing certificate")
    return SamlConfig(
        issuer=env["FF_SAML_ISSUER"],
        idp_entity_id=env["FF_SAML_IDP_ENTITY_ID"],
        idp_sso_url=env["FF_SAML_IDP_SSO_URL"],
        idp_certificate_pem=certificate,
        audience=env["FF_SAML_AUDIENCE"],
    )


def build_saml_router(*, config: SamlConfig, acs_url: str) -> APIRouter:
    router = APIRouter(prefix="/saml", tags=["saml"])

    @router.get("/metadata")
    async def metadata() -> str:
        return metadata_document(config, acs_url=acs_url)

    @router.post("/acs")
    async def acs(request: Request) -> dict[str, Any]:
        try:
            form = await request.form()
        except Exception as exc:  # noqa: BLE001 - malformed form
            raise HTTPException(status_code=400, detail="invalid SAML form") from exc
        value = form.get("SAMLResponse")
        if not isinstance(value, str) or not value:
            raise HTTPException(status_code=400, detail="SAMLResponse required")
        try:
            claims = verify_assertion(decode_post_binding(value), config)
        except FederationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        return {
            "user_id": claims["sub"],
            "roles": list(claims.get("roles", [])),
            "session": {"issuer": claims["iss"], "audience": claims["aud"]},
        }

    return router
