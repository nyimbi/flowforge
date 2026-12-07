"""U13: SAML assertion verification with a locally signed real assertion."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from defusedxml.lxml import fromstring as _parse_xml, tostring as _serialize_xml

ET = SimpleNamespace(fromstring=_parse_xml, tostring=_serialize_xml)

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import HTTPException
from signxml import SignatureMethod, XMLSigner, methods

from flowforge_saml import (
    FederationError,
    SamlConfig,
    SamlPrincipalExtractor,
    clear_replay_cache,
    decode_post_binding,
    metadata_document,
    verify_assertion,
)

SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
PROTOCOL = "urn:oasis:names:tc:SAML:2.0:protocol"


@pytest.fixture
def idp():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1)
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
    return key, cert, config


def _assertion(*, issuer="https://idp.example", audience="flowforge",
               subject="user-1", roles=("reviewer",), in_response_to=None,
               not_before=None, not_after=None, id="a1",
               conditions_xml=None, attributes_xml=None):
    now = datetime.now(timezone.utc)
    nb = not_before or now - timedelta(minutes=5)
    na = not_after or now + timedelta(minutes=5)
    attrs = attributes_xml if attributes_xml is not None else "".join(
        f'<saml:Attribute Name="roles"><saml:AttributeValue>{role}</saml:AttributeValue></saml:Attribute>'
        for role in roles
    )
    irt = f' InResponseTo="{in_response_to}"' if in_response_to else ""
    return f'''<samlp:Response xmlns:samlp="{PROTOCOL}" xmlns:saml="{SAML}"{irt}>
  <saml:Assertion ID="{id}">
    <saml:Issuer>{issuer}</saml:Issuer>
    <saml:Subject><saml:NameID>{subject}</saml:NameID></saml:Subject>
    {conditions_xml if conditions_xml is not None else f'<saml:Conditions NotBefore="{nb.isoformat()}" NotOnOrAfter="{na.isoformat()}"><saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction></saml:Conditions>'}
    <saml:AttributeStatement>{attrs}</saml:AttributeStatement>
  </saml:Assertion>
</samlp:Response>'''


def _sign(xml, key, cert):
    root = ET.fromstring(xml)
    assertion = root.find(f"{{{SAML}}}Assertion")
    signed = XMLSigner(
        method=methods.enveloped, signature_algorithm=SignatureMethod.RSA_SHA256,
    ).sign(assertion, key=key, cert=[cert.public_bytes(serialization.Encoding.PEM)])
    root.remove(assertion)
    root.append(signed)
    return ET.tostring(root)


def test_valid_assertion_and_metadata(idp):
    key, cert, config = idp
    xml = _sign(_assertion(in_response_to="req-1"), key, cert)
    claims = verify_assertion(xml, config)
    assert claims["sub"] == "user-1" and claims["roles"] == ["reviewer"]
    assert claims["in_response_to"] == "req-1"
    assert "WantAssertionsSigned" in metadata_document(config, acs_url="https://sp/acs")


def test_invalid_assertion_branches(idp):
    key, cert, config = idp
    with pytest.raises(FederationError, match="invalid SAML XML"):
        verify_assertion(b"not-xml", config)
    with pytest.raises(FederationError, match="invalid SAML signature"):
        verify_assertion(_sign(_assertion(), key, cert).replace(b"user-1", b"user-2"), config)
    with pytest.raises(FederationError, match="token issuer mismatch"):
        verify_assertion(_sign(_assertion(issuer="evil"), key, cert), config)
    with pytest.raises(FederationError, match="token not yet valid"):
        verify_assertion(_sign(_assertion(
            not_before=datetime.now(timezone.utc) + timedelta(hours=1),
        ), key, cert), config)
    with pytest.raises(FederationError, match="token expired"):
        verify_assertion(_sign(_assertion(
            not_after=datetime.now(timezone.utc) - timedelta(hours=1),
        ), key, cert), config)
    with pytest.raises(FederationError, match="token audience mismatch"):
        verify_assertion(_sign(_assertion(audience="other"), key, cert), config)
    with pytest.raises(FederationError, match="token missing subject"):
        verify_assertion(_sign(_assertion(subject=""), key, cert), config)
    with pytest.raises(FederationError, match="invalid SAML time"):
        verify_assertion(_sign(_assertion().replace(
            "NotBefore=\"", "NotBefore=\"bad-",
        ), key, cert), config)

    xml = _sign(_assertion(in_response_to="replay"), key, cert)
    verify_assertion(xml, config)
    with pytest.raises(FederationError, match="replayed SAML response"):
        verify_assertion(xml, config)


def test_binding_and_time_helpers():
    assert decode_post_binding(base64.b64encode(b"<xml/>").decode()) == b"<xml/>"
    with pytest.raises(FederationError, match="invalid SAMLResponse encoding"):
        decode_post_binding("!!!")


async def test_extractor(idp):
    key, cert, config = idp
    xml = _sign(_assertion(), key, cert)
    form = {"SAMLResponse": base64.b64encode(xml).decode()}

    class _Request:
        async def form(self):
            return form

    extractor = SamlPrincipalExtractor(config)
    principal = await extractor(_Request())
    assert principal.user_id == "user-1" and principal.roles == ("reviewer",)

    form = {}
    with pytest.raises(HTTPException, match="SAMLResponse required"):
        await extractor(_Request())

    class _Broken:
        async def form(self):
            raise RuntimeError("bad form")

    with pytest.raises(HTTPException, match="invalid SAML form"):
        await extractor(_Broken())

    form = {"SAMLResponse": base64.b64encode(_sign(_assertion(
        subject=""
    ), key, cert)).decode()}
    with pytest.raises(HTTPException, match="token missing subject"):
        await extractor(_Request())


def test_saml_optional_branches(idp):
    key, cert, config = idp
    with pytest.raises(FederationError, match="missing conditions"):
        verify_assertion(_sign(_assertion(conditions_xml=""), key, cert), config)

    claims = verify_assertion(_sign(_assertion(attributes_xml=(
        '<saml:Attribute Name="department"><saml:AttributeValue/>'
        '</saml:Attribute>'
        '<saml:Attribute Name="roles"><saml:AttributeValue/>'
        '<saml:AttributeValue>reviewer</saml:AttributeValue></saml:Attribute>'
    )), key, cert), config)
    assert claims["roles"] == ["reviewer"]

    with pytest.raises(FederationError, match="invalid SAML time"):
        verify_assertion(_sign(_assertion(conditions_xml=(
            '<saml:Conditions NotBefore="2026-01-01T00:00:00" '
            'NotOnOrAfter="2026-01-02T00:00:00Z">'
            '<saml:AudienceRestriction><saml:Audience>flowforge</saml:Audience>'
            '</saml:AudienceRestriction></saml:Conditions>'
        )), key, cert), config)
