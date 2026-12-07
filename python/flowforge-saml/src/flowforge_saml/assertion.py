"""SAML 2.0 assertion verification (U13)."""

from __future__ import annotations

import time
from base64 import b64decode
from typing import Any
from xml.etree import ElementTree as ET

from defusedxml.lxml import fromstring as safe_fromstring
from signxml import XMLVerifier

from .config import SamlConfig

_SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
_PROTOCOL = "urn:oasis:names:tc:SAML:2.0:protocol"
_REPLAY: dict[str, float] = {}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class FederationError(RuntimeError):
    """Raised when an assertion fails verification."""



def metadata_document(config: SamlConfig, *, acs_url: str) -> str:
    """Return SP metadata XML with a signed-assertion requirement."""
    entity = ET.Element("md:EntityDescriptor", {
        "xmlns:md": "urn:oasis:names:tc:SAML:2.0:metadata",
        "entityID": config.issuer,
    })
    sp = ET.SubElement(entity, "md:SPSSODescriptor", {
        "protocolSupportEnumeration": _PROTOCOL,
        "WantAssertionsSigned": "true",
    })
    ET.SubElement(sp, "md:AssertionConsumerService", {
        "Binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
        "Location": acs_url,
        "index": "0",
    })
    return ET.tostring(entity, encoding="unicode")


def verify_assertion(xml: bytes, config: SamlConfig, *, now: float | None = None) -> dict[str, Any]:
    """Verify signature, conditions and attributes; return mapped claims."""
    try:
        root = safe_fromstring(xml)
    except Exception as exc:  # noqa: BLE001 - untrusted XML
        raise FederationError("invalid SAML XML") from exc
    try:
        verified = XMLVerifier().verify(root, x509_cert=config.idp_certificate_pem)
    except Exception as exc:  # noqa: BLE001 - signature failures are opaque
        raise FederationError("invalid SAML signature") from exc
    verified = getattr(verified, "signed_xml", verified)

    issuer_elem = verified.find(f".//{{{_SAML}}}Issuer")
    issuer = issuer_elem.text if issuer_elem is not None else None
    if issuer != config.idp_entity_id:
        raise FederationError("token issuer mismatch")

    instant = time.time() if now is None else now
    skew = config.clock_skew_seconds
    conditions = verified.find(f".//{{{_SAML}}}Conditions")
    if conditions is None:
        raise FederationError("missing conditions")
    not_before = conditions.get("NotBefore")
    not_on_or_after = conditions.get("NotOnOrAfter")
    if not_before and _parse_time(not_before) - skew > instant:
        raise FederationError("token not yet valid")
    if not_on_or_after and instant > _parse_time(not_on_or_after) + skew:
        raise FederationError("token expired")
    audience_elems = verified.findall(f".//{{{_SAML}}}Audience")
    if config.audience not in [elem.text for elem in audience_elems]:
        raise FederationError("token audience mismatch")

    subject = verified.find(f".//{{{_SAML}}}NameID")
    subject_id = subject.text if subject is not None else None
    if not subject_id:
        raise FederationError("token missing subject")

    # The Response wrapper is outside the signed assertion. InResponseTo is
    # used only as a replay-cache key, never as an authority source.
    response = root if _local(root.tag) == "Response" else None
    in_response_to = response.get("InResponseTo") if response is not None else None
    if in_response_to:
        current = _REPLAY.get(in_response_to, 0)
        if current > instant:
            raise FederationError("replayed SAML response")
        _REPLAY[in_response_to] = instant + 600

    roles: list[str] = []
    for attr in verified.findall(f".//{{{_SAML}}}Attribute"):
        if attr.get("Name") != "roles":
            continue
        for value in attr.findall(f".//{{{_SAML}}}AttributeValue"):
            if value.text:
                roles.append(value.text)
    return {
        "sub": subject_id,
        "iss": issuer,
        "aud": config.audience,
        "roles": roles,
        "in_response_to": in_response_to,
    }


def _parse_time(value: str) -> float:
    from datetime import datetime

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FederationError("invalid SAML time") from exc
    if parsed.tzinfo is None:
        raise FederationError("invalid SAML time")
    return parsed.timestamp()


def clear_replay_cache() -> None:
    _REPLAY.clear()


def decode_post_binding(value: str) -> bytes:
    try:
        return b64decode(value, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise FederationError("invalid SAMLResponse encoding") from exc
