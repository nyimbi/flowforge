"""U38: signed short-lived portal links."""

from __future__ import annotations

import time

import pytest

from flowforge_fastapi.portal import PortalError, PortalToken, clear_nonces, decode, encode

NOW = 1_800_000_000.0


def test_valid_link_and_replay():
    clear_nonces()
    token = PortalToken("i1", "t1", "t1", NOW + 900, nonce="n1")
    value = encode(token, secret="s3cret")
    decoded = decode(value, secret="s3cret", tenant_id="t1", now=NOW)
    assert decoded.instance_id == "i1" and decoded.task_id == "t1"
    with pytest.raises(PortalError, match="replayed"):
        decode(value, secret="s3cret", tenant_id="t1", now=NOW)


def test_invalid_links():
    clear_nonces()
    with pytest.raises(PortalError, match="invalid portal scope"):
        encode(PortalToken("i", "t", "t1", NOW, scope="all"), secret="s")
    for value, secret, tenant, now in (
        ("bad", "s", "t1", NOW),
        ("a.b.c", "s", "t1", NOW),
        ("bm90Lmpzb24.bm90Lmpzb24", "s", "t1", NOW),
        (encode(PortalToken("i", "t", "t1", NOW - 1), secret="s"), "s", "t1", NOW),
        (encode(PortalToken("i", "t", "other", NOW + 10), secret="s"), "s", "t1", NOW),
    ):
        with pytest.raises(PortalError):
            decode(value, secret=secret, tenant_id=tenant, now=now)


def test_invalid_payload_with_valid_signature_and_no_nonce():
    import base64
    import hmac
    import hashlib

    clear_nonces()
    payload = base64.urlsafe_b64encode(b"not json").decode().rstrip("=")
    signature = base64.urlsafe_b64encode(
        hmac.new(b"s", payload.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    with pytest.raises(PortalError, match="portal link invalid"):
        decode(f"{payload}.{signature}", secret="s", tenant_id="t1", now=NOW)
    token = PortalToken("i1", "t1", "t1", NOW + 10)
    assert decode(encode(token, secret="s"), secret="s", tenant_id="t1", now=NOW).nonce == ""


def test_portal_http_surface():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from flowforge_fastapi import StaticTenantResolver
    from flowforge_fastapi.portal import build_portal_router

    clear_nonces()
    app = FastAPI()
    app.include_router(build_portal_router(
        secret="s", tenant_resolver=StaticTenantResolver("t1"),
    ))
    client = TestClient(app)
    value = encode(PortalToken("i1", "t1", "t1", time.time() + 900, nonce="http"), secret="s")
    response = client.get(f"/portal/tasks/{value}")
    assert response.status_code == 200
    assert response.json()["task_id"] == "t1"
    assert client.get("/portal/tasks/bad").status_code == 403
