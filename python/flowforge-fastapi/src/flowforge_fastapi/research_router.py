"""UX research ingestion and reporting (U16).

Only aggregate results are stored. Raw SUS answers are never persisted when
consent is false, and no user identifier is attached to a score.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from flowforge.ports.types import Principal

from .auth import PrincipalExtractor, TenantResolver, resolve_principal_extractor, resolve_tenant_resolver


class SusSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True)

    answers: list[int] = Field(min_length=10, max_length=10)
    surface: str = Field(min_length=1, max_length=64)
    consent: bool = False


def sus_score(answers: list[int]) -> float:
    total = sum(
        (answer - 1) if index % 2 == 0 else (5 - answer)
        for index, answer in enumerate(answers)
    )
    return round(total * 2.5, 2)


def sus_grade(score: float) -> str:
    if score >= 80.8:
        return "A"
    if score >= 74.1:
        return "B"
    if score >= 65.0:
        return "C"
    if score >= 51.7:
        return "D"
    return "F"


def build_research_router(
    *,
    session_factory: Any,
    principal_extractor: PrincipalExtractor | None = None,
    tenant_resolver: TenantResolver | None = None,
    allow_test_defaults: bool = False,
) -> APIRouter:
    extractor = resolve_principal_extractor(
        principal_extractor, allow_test_defaults=allow_test_defaults,
        surface="build_research_router",
    )
    tenants = resolve_tenant_resolver(
        tenant_resolver, allow_test_defaults=allow_test_defaults,
        surface="build_research_router",
    )

    async def _principal_dep(request: Request) -> Principal:
        return await extractor(request)

    async def _tenant_dep(
        request: Request, principal: Principal = Depends(_principal_dep),
    ) -> str:
        return await tenants(request, principal)

    router = APIRouter(prefix="/research", tags=["research"])

    @router.post("/sus")
    async def submit_sus(
        body: SusSubmission,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        if any(answer < 1 or answer > 5 for answer in body.answers):
            raise HTTPException(status_code=422, detail="SUS answers must be 1..5")
        if not body.consent:
            raise HTTPException(status_code=403, detail="consent required")
        score = sus_score(body.answers)
        grade = sus_grade(score)
        from flowforge.ids import new_id
        from datetime import datetime, timezone

        async with session_factory() as session:
            await session.execute(text(
                "INSERT INTO workflow_research_sus "
                "(id, surface, score, grade, consent, created_at) "
                "VALUES (:id, :surface, :score, :grade, :consent, :created_at)"
            ), {
                "id": new_id(), "surface": body.surface, "score": score,
                "grade": grade, "consent": True,
                "created_at": datetime.now(timezone.utc),
            })
            await session.commit()
        return {"score": score, "grade": grade}

    @router.get("/report")
    async def report(
        surface: str | None = None,
        days: int = 30,
        tenant_id: str = Depends(_tenant_dep),
    ) -> dict[str, Any]:
        if days < 1 or days > 365:
            raise HTTPException(status_code=422, detail="days must be 1..365")
        from datetime import datetime, timezone

        since = datetime.now(timezone.utc) - timedelta(days=days)
        sql = (
            "SELECT surface, COUNT(*), AVG(score) FROM workflow_research_sus "
            "WHERE created_at >= :since"
        )
        params: dict[str, Any] = {"since": since}
        if surface:
            sql += " AND surface = :surface"
            params["surface"] = surface
        sql += " GROUP BY surface ORDER BY surface"
        async with session_factory() as session:
            rows = (await session.execute(text(sql), params)).all()
        return {
            "items": [
                {"surface": row[0], "responses": row[1], "mean_score": round(float(row[2]), 2)}
                for row in rows
            ],
        }

    return router
