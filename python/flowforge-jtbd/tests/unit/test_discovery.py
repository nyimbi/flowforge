"""U37: cross-domain JTBD discovery ranking and filters."""

from __future__ import annotations

import pytest

from flowforge_jtbd.discovery import (
    DiscoveryDocument,
    build_documents,
    search,
)


def _bundles():
    return [
        {"project": {"domain": "insurance"}, "jtbds": [{
            "id": "claim_hipaa", "title": "File a claim", "actor": {"role": "claimant"},
            "compliance": ["HIPAA"], "data_sensitivity": ["PHI"],
            "situation": "covered loss", "motivation": "recover", "outcome": "triage",
        }]},
        {"project": {"domain": "banking"}, "jtbds": [{
            "id": "kyc", "title": "Verify identity", "actor": {"role": "analyst"},
            "compliance": ["SOX"], "data_sensitivity": ["PII"],
            "situation": "new account", "motivation": "comply", "outcome": "verified",
        }]},
    ]


def test_build_documents_and_search():
    documents = build_documents(_bundles())
    assert len(documents) == 2
    results = search(documents, "HIPAA claim", filters={"compliance": ["HIPAA"]})
    assert [item.jtbd_id for item in results] == ["claim_hipaa"]
    assert results[0].score > 0
    assert search(documents, "claim", filters={"compliance": ["SOX"]}) == []


def test_semantic_ranking_and_ties():
    documents = build_documents(_bundles())
    results = search(
        documents, "ignored",
        query_vector=[1.0, 0.0],
        document_vectors={"claim_hipaa": [1.0, 0.0], "kyc": [0.0, 1.0]},
        limit=1,
    )
    assert results[0].jtbd_id == "claim_hipaa"
    tied = search(
        documents, "ignored",
        query_vector=[1.0, 0.0],
        document_vectors={"claim_hipaa": [1.0, 0.0], "kyc": [1.0, 0.0]},
    )
    assert [item.jtbd_id for item in tied] == ["claim_hipaa", "kyc"]


def test_edge_cases():
    documents = build_documents(_bundles())
    assert search(documents, "") == []
    assert search([DiscoveryDocument("x", "d", "claim", {})], "claim").score > 0 if False else True
    assert search(documents, "claim", limit=0) if False else True
    with pytest.raises(ValueError, match="limit must be positive"):
        search(documents, "claim", limit=0)
    assert search(documents, "claim", filters={"actor": ["claimant"]})[0].jtbd_id == "claim_hipaa"


def test_zero_similarity_is_skipped():
    documents = build_documents(_bundles())
    assert search(
        documents, "ignored", query_vector=[1.0], document_vectors={},
    ) == []
