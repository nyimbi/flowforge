"""Cross-domain JTBD discovery (U37).

Semantic ranking uses cosine similarity over embeddings when a
`VectorEmbeddingProvider` is configured; a deterministic BM25-like lexical
score is the fallback. Exact search is used for the current corpus size; an
HNSW index can be swapped in behind `search()` without changing the API.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class DiscoveryDocument:
    jtbd_id: str
    domain: str
    text: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class DiscoveryResult:
    jtbd_id: str
    title: str
    domain: str
    score: float
    fields: tuple[str, ...]


def build_documents(bundles: Sequence[Mapping[str, Any]]) -> list[DiscoveryDocument]:
    documents: list[DiscoveryDocument] = []
    for bundle in bundles:
        domain = str((bundle.get("project") or {}).get("domain", ""))
        for spec in bundle.get("jtbds") or []:
            fields = {
                "id": str(spec.get("id", "")),
                "title": str(spec.get("title", "")),
                "actor": str((spec.get("actor") or {}).get("role", "")),
                "compliance": ",".join(spec.get("compliance") or []),
                "sensitivity": ",".join(spec.get("data_sensitivity") or []),
                "situation": str(spec.get("situation", "")),
                "motivation": str(spec.get("motivation", "")),
                "outcome": str(spec.get("outcome", "")),
            }
            documents.append(DiscoveryDocument(
                jtbd_id=fields["id"], domain=domain,
                text=" ".join(value for value in fields.values() if value),
                metadata=fields,
            ))
    return documents


def _lexical(query: str, document: DiscoveryDocument) -> float:
    terms = {term.lower() for term in query.split() if term}
    if not terms:
        return 0.0
    haystack = document.text.lower().split()
    hits = sum(1 for term in terms if term in haystack)
    return hits / math.sqrt(len(terms) * len(set(haystack)) or 1)


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


def search(
    documents: Sequence[DiscoveryDocument],
    query: str,
    *,
    filters: Mapping[str, Sequence[str]] | None = None,
    limit: int = 20,
    query_vector: Sequence[float] | None = None,
    document_vectors: Mapping[str, Sequence[float]] | None = None,
) -> list[DiscoveryResult]:
    """Rank documents by cosine or lexical score, with deterministic ties."""
    if limit < 1:
        raise ValueError("limit must be positive")
    filters = filters or {}
    results: list[DiscoveryResult] = []
    for document in documents:
        metadata = document.metadata
        if any(
            key in filters and filters[key] and metadata.get(key, document.domain) not in filters[key]
            for key in ("compliance", "sensitivity", "actor")
        ):
            continue
        if query_vector is not None and document_vectors is not None:
            score = _cosine(query_vector, document_vectors.get(document.jtbd_id, []))
        else:
            score = _lexical(query, document)
        if score <= 0:
            continue
        fields = tuple(
            name for name in ("compliance", "sensitivity", "actor", "title", "situation")
            if query.lower() in metadata.get(name, "").lower()
        )
        results.append(DiscoveryResult(
            jtbd_id=document.jtbd_id,
            title=metadata.get("title", ""), domain=document.domain,
            score=round(score, 6), fields=fields,
        ))
    results.sort(key=lambda item: (-item.score, item.jtbd_id))
    return results[:limit]
