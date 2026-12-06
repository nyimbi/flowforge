"""OIDC federation: real RS256 signatures, real JWKS discovery over file URLs."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from starlette.requests import Request

from flowforge_fastapi.federation import (
    FederationError,
    FederatedPrincipalExtractor,
    OidcConfig,
    discover,
    fetch_json,
    verify_id_token,
)

ISSUER = "https://idp.example.test"
CONFIG = OidcConfig(issuer=ISSUER, audience="flowforge", client_id="ff")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


@pytest.fixture
def idp(tmp_path: Path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    jwk = {
        "kty": "RSA", "kid": "k1", "use": "sig",
        "n": _b64(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }
    jwks_path = tmp_path / "jwks.json"
    jwks_path.write_text(json.dumps({"keys": [jwk]}))
    discovery_path = tmp_path / "discovery.json"
    discovery_path.write_text(json.dumps({
        "issuer": ISSUER, "jwks_uri": jwks_path.as_uri(),
    }))
    jwks = {"keys": [jwk]}

    def sign(claims: dict, *, kid: str = "k1", alg: str = "RS256") -> str:
        header = _b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
        payload = _b64(json.dumps(claims).encode())
        signed = f"{header}.{payload}".encode()
        signature = key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        return f"{header}.{payload}.{_b64(signature)}"

    def token(**overrides) -> str:
        claims = {
            "iss": ISSUER, "aud": ["flowforge", "other"], "sub": "user-1",
            "exp": time.time() + 600, "iat": time.time(), "nbf": time.time(),
            "roles": ["reviewer"],
        }
        claims.update(overrides)
        return sign(claims)

    return token, sign, jwks, discovery_path.as_uri()


def test_fetch_json_and_discovery(tmp_path: Path, idp):
    _, _, jwks, discovery_url = idp
    assert asyncio.run(fetch_json(discovery_url))["issuer"] == ISSUER
    with pytest.raises(FederationError, match="cannot fetch"):
        asyncio.run(fetch_json((tmp_path / "missing.json").as_uri()))

    async def getter(url: str) -> dict:
        return {"issuer": "https://evil.example.test"}

    with pytest.raises(FederationError, match="issuer mismatch"):
        asyncio.run(discover(CONFIG, get_json=getter))
    async def valid_getter(url: str) -> dict:
        return {"issuer": ISSUER, "jwks_uri": "https://idp.example.test/keys"}

    assert asyncio.run(discover(CONFIG, get_json=valid_getter))["jwks_uri"].endswith("/keys")
    assert jwks["keys"][0]["kty"] == "RSA"


def test_verify_token_success_and_rejections(idp):
    token, sign, jwks, _ = idp
    claims = verify_id_token(token(), jwks=jwks, config=CONFIG)
    assert claims["sub"] == "user-1"
    assert verify_id_token(token(aud="flowforge"), jwks=jwks, config=CONFIG)["sub"] == "user-1"

    bad_tokens = [
        ("malformed token", "a.b"),
        ("unsupported token algorithm", sign({"sub": "x"}, alg="HS256")),
        ("no matching signing key", sign({"sub": "x"}, kid="other")),
        ("invalid token signature", token()[:-2] + "xx"),
        ("token issuer mismatch", token(iss="https://evil.example.test")),
        ("token audience mismatch", token(aud=["other"])),
        ("token missing subject", token(sub="")),
        ("token expired", token(exp=time.time() - 1000)),
        ("token issued in the future", token(iat=time.time() + 1000)),
        ("token not yet valid", token(nbf=time.time() + 1000)),
    ]
    for expected, bad in bad_tokens:
        with pytest.raises(FederationError, match=expected):
            verify_id_token(bad, jwks=jwks, config=CONFIG)


def test_unsupported_jwk_and_claim_shapes(idp):
    token, _, jwks, _ = idp
    with pytest.raises(FederationError, match="unsupported JWK key type"):
        verify_id_token(token(), jwks={"keys": [{**jwks["keys"][0], "kty": "EC"}]}, config=CONFIG)
    with pytest.raises(FederationError, match="audience mismatch"):
        verify_id_token(token(aud=None), jwks=jwks, config=CONFIG)
    assert not verify_id_token(token(roles=[]), jwks=jwks, config=CONFIG)["roles"]


def _request(header: str | None) -> Request:
    headers = {"authorization": header} if header else {}
    return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})


def test_extractor_end_to_end(idp, tmp_path: Path):
    token, _, jwks, discovery_url = idp

    async def getter(url: str) -> dict:
        if url.endswith("/.well-known/openid-configuration"):
            return {"issuer": ISSUER, "jwks_uri": (tmp_path / "jwks.json").as_uri()}
        return jwks

    extractor = FederatedPrincipalExtractor(CONFIG, get_json=getter)
    principal = asyncio.run(extractor(_request(f"Bearer {token()}")))
    assert principal.user_id == "user-1" and principal.roles == ("reviewer",)

    # Second call uses the cached JWKS (no re-discovery).
    assert asyncio.run(extractor(_request(f"Bearer {token(sub='user-2')}"))).user_id == "user-2"

    direct = FederatedPrincipalExtractor(
        CONFIG, jwks_url=(tmp_path / "jwks.json").as_uri(), get_json=getter,
    )
    assert asyncio.run(direct(_request(f"bearer {token()}"))).is_system is False
    system = asyncio.run(direct(_request(f"bearer {token(is_system=True, roles=[])}")))
    assert system.is_system is True and system.roles == ()

    for header in (None, "Basic abc", f"Bearer {token(aud='other')}"):
        with pytest.raises(Exception):
            asyncio.run(extractor(_request(header)))
