"""U40: signed definition bundles."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from flowforge.dsl.bundle import (
    BundleInvalid,
    build_bundle,
    canonical_bytes,
    checksum,
    verify_bundle,
)


class Signer:
    def __init__(self, secret: bytes = b"secret") -> None:
        self.secret = secret

    def sign(self, payload: bytes) -> str:
        return hmac.new(self.secret, payload, hashlib.sha256).hexdigest()

    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


def _definition():
    return {
        "key": "claim", "version": "1.0.0", "subject_kind": "claim",
        "initial_state": "draft",
        "states": [{"name": "draft", "kind": "automatic"},
                   {"name": "done", "kind": "terminal_success"}],
        "transitions": [{"id": "t1", "from_state": "draft", "to_state": "done", "event": "go"}],
    }


def test_build_verify_round_trip():
    signer = Signer()
    bundle = build_bundle([_definition()], signer=signer)
    assert bundle["schema_version"] == 1
    assert verify_bundle(bundle, verifier=signer)[0].key == "claim"
    assert canonical_bytes({"b": 1, "a": 2}) == b'{"a":2,"b":1}'
    from flowforge.dsl import WorkflowDef

    normalized = WorkflowDef.model_validate(_definition()).model_dump(mode="json")
    assert checksum(normalized) == bundle["checksums"]["claim"]


def test_invalid_bundles():
    signer = Signer()
    bundle = build_bundle([_definition()], signer=signer)
    bad_verifier = Signer(b"other")
    with pytest.raises(BundleInvalid, match="object"):
        verify_bundle([], verifier=signer)
    with pytest.raises(BundleInvalid, match="schema version"):
        verify_bundle({**bundle, "schema_version": 9}, verifier=signer)
    with pytest.raises(BundleInvalid, match="missing definitions"):
        verify_bundle({"schema_version": 1}, verifier=signer)
    with pytest.raises(BundleInvalid, match="signature"):
        verify_bundle(bundle, verifier=bad_verifier)
    tampered = json.loads(json.dumps(bundle))
    tampered["definitions"][0]["initial_state"] = "done"
    with pytest.raises(BundleInvalid, match="signature|checksum"):
        verify_bundle(tampered, verifier=signer)
    mismatch = json.loads(json.dumps(bundle))
    mismatch["checksums"]["claim"] = "bad"
    from flowforge.dsl.bundle import canonical_bytes

    mismatch["signature"] = signer.sign(canonical_bytes({
        "schema_version": 1, "definitions": mismatch["definitions"],
        "checksums": mismatch["checksums"],
    }))
    with pytest.raises(BundleInvalid, match="checksum mismatch"):
        verify_bundle(mismatch, verifier=signer)
    with pytest.raises(BundleInvalid, match="at least one"):
        build_bundle([], signer=signer)


def test_catalog_port_protocol():
    from flowforge.ports.catalog import CatalogPort

    class Fake:
        async def get(self, tenant_id, lang, key):
            return None

        async def upsert(self, tenant_id, lang, key, value):
            return None

    assert isinstance(Fake(), CatalogPort)
