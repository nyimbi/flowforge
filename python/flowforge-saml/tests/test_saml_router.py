"""SAML ACS and metadata HTTP surface."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lxml import etree as ET
from signxml import SignatureMethod, XMLSigner, methods

from flowforge_saml import SamlConfig, build_saml_router, config_from_env
from flowforge_saml.assertion import clear_replay_cache

SAML = "urn:oasis:names:tc:SAML:2.0:assertion"


@pytest.fixture
def idp():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp")])
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(1)
        .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    config = SamlConfig(
        issuer="https://sp.example", idp_entity_id="https://idp.example",
        idp_sso_url="https://idp.example/sso", idp_certificate_pem=pem,
        audience="flowforge",
    )
    clear_replay_cache()
    return key, cert, config, pem


def _signed(key, cert):
    now = datetime.now(timezone.utc)
    root = ET.fromstring(
        f'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" '
        f'xmlns:saml="{SAML}">'
        f'<saml:Assertion ID="a1"><saml:Issuer>https://idp.example</saml:Issuer>'
        f'<saml:Subject><saml:NameID>user-1</saml:NameID></saml:Subject>'
        f'<saml:Conditions NotBefore="{(now - timedelta(minutes=5)).isoformat()}" '
        f'NotOnOrAfter="{(now + timedelta(minutes=5)).isoformat()}">'
        '<saml:AudienceRestriction><saml:Audience>flowforge</saml:Audience>'
        '</saml:AudienceRestriction></saml:Conditions>'
        '<saml:AttributeStatement><saml:Attribute Name="roles">'
        '<saml:AttributeValue>reviewer</saml:AttributeValue>'
        '</saml:Attribute></saml:AttributeStatement></saml:Assertion></samlp:Response>'
    )
    assertion = root.find(f"{{{SAML}}}Assertion")
    signed = XMLSigner(
        method=methods.enveloped, signature_algorithm=SignatureMethod.RSA_SHA256,
    ).sign(assertion, key=key, cert=[cert.public_bytes(serialization.Encoding.PEM)])
    root.remove(assertion)
    root.append(signed)
    return ET.tostring(root)


def test_config_from_env(idp):
    _, _, _, pem = idp
    config = config_from_env({
        "FF_SAML_ISSUER": "sp", "FF_SAML_IDP_ENTITY_ID": "idp",
        "FF_SAML_IDP_SSO_URL": "sso", "FF_SAML_AUDIENCE": "aud",
        "FF_SAML_CERTIFICATE_PEM": pem,
    })
    assert config.issuer == "sp"
    with pytest.raises(ValueError, match="missing SAML settings"):
        config_from_env({})
    with pytest.raises(ValueError, match="missing SAML signing certificate"):
        config_from_env({
            "FF_SAML_ISSUER": "sp", "FF_SAML_IDP_ENTITY_ID": "idp",
            "FF_SAML_IDP_SSO_URL": "sso", "FF_SAML_AUDIENCE": "aud",
        })


def test_config_from_certificate_path(idp, tmp_path):
    _, _, _, pem = idp
    path = tmp_path / "cert.pem"
    path.write_text(pem)
    config = config_from_env({
        "FF_SAML_ISSUER": "sp", "FF_SAML_IDP_ENTITY_ID": "idp",
        "FF_SAML_IDP_SSO_URL": "sso", "FF_SAML_AUDIENCE": "aud",
        "FF_SAML_CERTIFICATE_PATH": str(path),
    })
    assert config.idp_certificate_pem == pem


def test_acs_and_metadata(idp):
    key, cert, config, _ = idp
    app = FastAPI()
    app.include_router(build_saml_router(
        config=config, acs_url="https://sp.example/saml/acs",
    ))
    client = TestClient(app)
    metadata = client.get("/saml/metadata")
    assert metadata.status_code == 200 and "WantAssertionsSigned" in metadata.text

    xml = _signed(key, cert)
    response = client.post("/saml/acs", data={"SAMLResponse": base64.b64encode(xml).decode()})
    assert response.status_code == 200
    assert response.json()["user_id"] == "user-1"
    assert response.json()["roles"] == ["reviewer"]

    assert client.post("/saml/acs", data={}).status_code == 400
    assert client.post("/saml/acs", content=b"bad", headers={
        "content-type": "application/x-www-form-urlencoded",
    }).status_code == 400
    assert client.post("/saml/acs", data={
        "SAMLResponse": base64.b64encode(b"<bad/>").decode(),
    }).status_code == 401


def test_malformed_form_branch(idp):
    import asyncio

    from fastapi import HTTPException

    _, _, config, _ = idp
    router = build_saml_router(config=config, acs_url="https://sp/acs")
    endpoint = next(route for route in router.routes if route.path.endswith("/acs")).endpoint

    class BadRequest:
        async def form(self):
            raise RuntimeError("broken form")

    with pytest.raises(HTTPException, match="invalid SAML form"):
        asyncio.run(endpoint(BadRequest()))
