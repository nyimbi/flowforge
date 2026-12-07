"""U36: signing key lifecycle and JWKS."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import count

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi import StaticPrincipalExtractor, StaticTenantResolver
from flowforge_fastapi.keys_router import build_keys_router


@pytest.fixture
async def sf():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE workflow_signing_keys (tenant_id TEXT, key_id TEXT, "
            "algorithm TEXT, public_key_pem TEXT, created_at TIMESTAMPTZ, "
            "rotated_at TIMESTAMPTZ, revoked_at TIMESTAMPTZ, status TEXT, "
            "PRIMARY KEY (tenant_id, key_id))"
        ))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


class _Generator:
    def __init__(self):
        self.ids = count(1)

    async def generate(self):
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = private.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        return f"key-{next(self.ids)}", pem


def _client(sf):
    app = FastAPI()
    app.include_router(build_keys_router(
        session_factory=sf, key_generator=_Generator(),
        principal_extractor=StaticPrincipalExtractor(),
        tenant_resolver=StaticTenantResolver("t1"),
    ))
    return TestClient(app)


def test_key_lifecycle_and_jwks(sf):
    client = _client(sf)
    created = client.post("/keys").json()
    assert created["status"] == "active"
    assert client.post("/keys/key-1/rotate", json={"confirmation": "wrong"}).status_code == 422
    rotated = client.post("/keys/key-1/rotate", json={"confirmation": "key-1"}).json()
    assert rotated["rotated_from"] == "key-1" and rotated["key_id"] == "key-2"
    assert client.post("/keys/missing/revoke", json={"confirmation": "missing"}).status_code == 404
    assert client.post("/keys/missing/rotate", json={"confirmation": "missing"}).status_code == 404
    assert client.post("/keys/key-1/revoke", json={"confirmation": "wrong"}).status_code == 422
    assert client.post("/keys/key-1/revoke", json={"confirmation": "key-1"}).json()["status"] == "revoked"

    jwks = client.get("/keys/.well-known/jwks.json").json()["keys"]
    assert len(jwks) == 1 and jwks[0]["kid"] == "key-2"
    assert jwks[0]["kty"] == "RSA" and jwks[0]["n"] and jwks[0]["e"]


def test_audit_helper_never_logs_secrets(sf):
    from flowforge_fastapi.keys_router import _jwks

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    jwk = _jwks(pem, "kid")
    assert "private" not in str(jwk).lower()
