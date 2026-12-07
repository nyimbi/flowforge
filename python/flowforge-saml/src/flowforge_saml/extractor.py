"""FastAPI principal extractor for SAML POST responses (U13)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from flowforge.ports.types import Principal

from .assertion import FederationError, decode_post_binding, verify_assertion
from .config import SamlConfig


class SamlPrincipalExtractor:
    def __init__(self, config: SamlConfig) -> None:
        self._config = config

    async def __call__(self, request: Request) -> Principal:
        try:
            form = await request.form()
        except Exception as exc:  # noqa: BLE001 - malformed form
            raise HTTPException(status_code=401, detail="invalid SAML form") from exc
        value = form.get("SAMLResponse")
        if not isinstance(value, str) or not value:
            raise HTTPException(status_code=401, detail="SAMLResponse required")
        try:
            claims = verify_assertion(decode_post_binding(value), self._config)
        except FederationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        return Principal(
            user_id=str(claims["sub"]),
            roles=tuple(str(role) for role in claims.get("roles", [])),
            is_system=False,
        )
