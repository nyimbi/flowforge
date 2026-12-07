"""JTBD discovery HTTP surface (U37)."""

from __future__ import annotations

from typing import Any, Mapping

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from flowforge_jtbd.discovery import build_documents, search


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    query: str
    bundles: list[dict[str, Any]]
    filters: dict[str, list[str]] = {}
    limit: int = 20


def build_discovery_router() -> APIRouter:
    router = APIRouter(prefix="/discovery", tags=["discovery"])

    @router.post("/jtbds")
    async def discover(body: DiscoveryRequest) -> dict[str, Any]:
        documents = build_documents(body.bundles)
        results = search(
            documents, body.query,
            filters=body.filters, limit=body.limit,
        )
        return {
            "items": [
                {
                    "id": item.jtbd_id, "title": item.title,
                    "domain": item.domain, "score": item.score,
                    "fields": list(item.fields),
                }
                for item in results
            ],
        }

    return router
