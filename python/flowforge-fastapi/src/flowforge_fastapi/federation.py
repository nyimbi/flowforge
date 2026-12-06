"""External IdP federation via OIDC discovery and RS256 ID tokens (P3).

No third-party auth SDK is needed: discovery/JWKS are plain HTTPS JSON and
signature verification uses ``cryptography``. Hosts inject the HTTP getter
so tests can run a real local IdP without network access.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, Awaitable, Callable, Mapping
from urllib.error import URLError
from urllib.request import urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor

JsonGetter = Callable[[str], Awaitable[dict[str, Any]]]


class FederationError(Exception):
    """Raised when a discovery document or token fails verification."""


class OidcConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    issuer: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    leeway_seconds: int = Field(default=60, ge=0, le=3600)


def _fetch_sync(url: str, timeout: float) -> dict[str, Any]:
    try:
        with urlopen(url, timeout=timeout) as response:  # noqa: S310 - host-configured URL
            return json.load(response)
    except (URLError, TimeoutError, ValueError) as exc:
        raise FederationError(f"cannot fetch {url}: {exc}") from exc


async def fetch_json(url: str, *, timeout: float = 5.0) -> dict[str, Any]:
    return await asyncio.to_thread(_fetch_sync, url, timeout)


async def discover(config: OidcConfig, *, get_json: JsonGetter = fetch_json) -> dict[str, Any]:
    """Fetch and validate the OIDC discovery document."""
    url = config.issuer.rstrip("/") + "/.well-known/openid-configuration"
    document = await get_json(url)
    if document.get("issuer") != config.issuer:
        raise FederationError("discovery issuer mismatch")
    return document


def _urlsafe_decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _public_key(jwk: Mapping[str, Any]) -> rsa.RSAPublicKey:
    if jwk.get("kty") != "RSA":
        raise FederationError("unsupported JWK key type")
    modulus = int.from_bytes(_urlsafe_decode(str(jwk["n"])), "big")
    exponent = int.from_bytes(_urlsafe_decode(str(jwk["e"])), "big")
    return rsa.RSAPublicNumbers(exponent, modulus).public_key()


def verify_id_token(
    token: str,
    *,
    jwks: Mapping[str, Any],
    config: OidcConfig,
    now: float | None = None,
) -> dict[str, Any]:
    """Verify an RS256 ID token's signature and standard claims."""
    parts = token.split(".")
    if len(parts) != 3:
        raise FederationError("malformed token")
    header = json.loads(_urlsafe_decode(parts[0]))
    if header.get("alg") != "RS256":
        raise FederationError("unsupported token algorithm")
    kid = header.get("kid")
    keys = jwks.get("keys", [])
    key = next(
        (k for k in keys if k.get("kid") == kid and k.get("use", "sig") == "sig"),
        None,
    )
    if key is None:
        raise FederationError("no matching signing key")
    signed = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        _public_key(key).verify(
            _urlsafe_decode(parts[2]), signed, padding.PKCS1v15(), hashes.SHA256()
        )
    except (InvalidSignature, ValueError) as exc:
        raise FederationError("invalid token signature") from exc

    claims = json.loads(_urlsafe_decode(parts[1]))
    current = time.time() if now is None else now
    leeway = config.leeway_seconds
    if claims.get("iss") != config.issuer:
        raise FederationError("token issuer mismatch")
    audience = claims.get("aud")
    audiences = [audience] if isinstance(audience, str) else list(audience or [])
    if config.audience not in audiences:
        raise FederationError("token audience mismatch")
    if not claims.get("sub"):
        raise FederationError("token missing subject")
    if float(claims.get("exp", 0)) + leeway < current:
        raise FederationError("token expired")
    if float(claims.get("iat", 0)) - leeway > current:
        raise FederationError("token issued in the future")
    if float(claims.get("nbf", 0)) - leeway > current:
        raise FederationError("token not yet valid")
    return claims


class FederatedPrincipalExtractor:
    """``PrincipalExtractor`` backed by an external OIDC provider."""

    def __init__(
        self,
        config: OidcConfig,
        *,
        jwks_url: str | None = None,
        get_json: JsonGetter = fetch_json,
    ) -> None:
        self._config = config
        self._get_json = get_json
        self._jwks_url = jwks_url
        self._cached: dict[str, Any] | None = None

    async def _keys(self) -> dict[str, Any]:
        if self._cached is None:
            url = self._jwks_url
            if url is None:
                document = await discover(self._config, get_json=self._get_json)
                url = str(document["jwks_uri"])
            self._cached = await self._get_json(url)
        return self._cached

    async def __call__(self, request: Request) -> Principal:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="bearer token required")
        try:
            claims = verify_id_token(token, jwks=await self._keys(), config=self._config)
        except FederationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        roles = claims.get("roles", [])
        return Principal(
            user_id=str(claims["sub"]),
            roles=tuple(str(role) for role in roles),
            is_system=bool(claims.get("is_system", False)),
        )
